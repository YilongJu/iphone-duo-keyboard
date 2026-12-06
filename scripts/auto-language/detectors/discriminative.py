"""Discriminative detectors: classifiers trained on the labelled dev prefixes.

Four variants share one featurizer:
    discriminative_lr        logistic regression on hashed character n-grams of the prefix, plus
                             handmade features (Pinyin parse, segment length, spaces, vowel share).
    discriminative_gbdt      a small LightGBM tree model on the same hashed n-grams and handmade
                             features.
    discriminative_gbdt_lex  the tree model plus English word-list and Pinyin-dictionary features.
    discriminative_gru       a one-layer character GRU that reads the prefix one character at a
                             time, with the Pinyin parse state of the current segment as two
                             extra inputs.

Each detector trains on the prefixes of the dev streams only. A held-out part of dev (grouped by
the Tatoeba or web source, so one clause never sits on both sides) serves early stopping. The
test half never reaches fit().

p_chinese() returns sigmoid(logit / SCORE_TEMPERATURE). The division keeps confident scores
apart, so the scorer can still split them with a threshold.
"""
import math
import zlib
from functools import lru_cache

import numpy as np

import benchmark
from detectors.base import Detector

SCORE_TEMPERATURE = 16.0
VOWELS = set("aeiouv")
PINYIN_INITIAL_LETTERS = set("bpmfdtnlgkhjqxzcsryw")
HELD_OUT_SHARE = 0.15


# ---- Pinyin helpers ----

def min_skips(letters: str, open_end: bool) -> int:
    """The fewest letters to drop so that the rest splits into whole syllables. With open_end
    the last syllable may be a prefix of a syllable. An apostrophe counts as a free split."""
    syllables = benchmark.pinyin_syllables()
    prefixes = benchmark.pinyin_syllable_prefixes()
    text = letters.replace("'", "")
    n = len(text)
    if n == 0:
        return 0
    big = n + 1
    cost = [0] + [big] * n
    for end in range(1, n + 1):
        best = cost[end - 1] + 1
        for start in range(max(0, end - benchmark.LONGEST_SYLLABLE), end):
            if cost[start] < best and text[start:end] in syllables:
                best = cost[start]
        cost[end] = best
    if not open_end:
        return cost[n]
    best = cost[n]
    for start in range(max(0, n - benchmark.LONGEST_SYLLABLE), n):
        if cost[start] < best and text[start:] in prefixes:
            best = cost[start]
    return best


def segment_state(prefix: str) -> tuple[list[str], str]:
    """The segments the person has ended with a space, and the open segment being typed."""
    parts = prefix.split(" ")
    return parts[:-1], parts[-1]


# ---- English word list (used only by featurizers with use_words=True) ----

@lru_cache(maxsize=1)
def english_rank_tables() -> tuple[dict, dict]:
    """word -> frequency rank (0 = most frequent), and word prefix -> best rank of a word with it."""
    words = [line.strip() for line in benchmark.ENGLISH_WORDS_FILE.read_text(encoding="utf-8").splitlines()]
    words = [word for word in words if word and not word.startswith("#")]
    rank = {}
    best_prefix = {}
    for index, word in enumerate(words):
        rank.setdefault(word, index)
        for end in range(1, len(word) + 1):
            best_prefix.setdefault(word[:end], index)
    return rank, best_prefix


# ---- Chinese lexicon (used only by featurizers with use_lexicon=True) ----

PINYIN_DICTIONARY_FILE = benchmark.HERE.parent.parent / "Shared" / "pinyin-dictionary.txt"
LOG_PROBABILITY_STEP = 0.125  # log P is rounded to this step, so one byte per word would ship it


@lru_cache(maxsize=1)
def pinyin_word_tables() -> tuple[dict, dict, tuple]:
    """Pinyin word -> rounded log P (frequency summed over its hanzi), prefix -> best rounded
    log P of a word with that prefix, and the word lengths that occur."""
    totals = {}
    for line in PINYIN_DICTIONARY_FILE.read_text(encoding="utf-8").splitlines():
        fields = line.split("\t")
        if len(fields) != 3:
            raise ValueError(f"{PINYIN_DICTIONARY_FILE}: bad line {line!r}")
        totals[fields[0]] = totals.get(fields[0], 0.0) + float(fields[2])
    grand = sum(totals.values())
    log_p = {word: -round(-math.log(count / grand) / LOG_PROBABILITY_STEP) * LOG_PROBABILITY_STEP for word, count in totals.items()}
    best_prefix = {}
    for word, value in log_p.items():
        for end in range(1, len(word) + 1):
            piece = word[:end]
            if value > best_prefix.get(piece, -math.inf):
                best_prefix[piece] = value
    return log_p, best_prefix, tuple(sorted({len(word) for word in log_p}))


def pinyin_lexicon_bytes() -> int:
    """Each distinct Pinyin word as text with a newline, plus one byte for its log P."""
    log_p, _, _ = pinyin_word_tables()
    return sum(len(word) + 2 for word in log_p)


def lexicon_split(letters: str, open_end: bool) -> tuple[float, int] | None:
    """The best split of the letters into dictionary Pinyin words: (sum of log P, word count).
    With open_end the last piece may be a prefix of a word. None when no split exists."""
    log_p, best_prefix, lengths = pinyin_word_tables()
    n = len(letters)
    if n == 0:
        return None
    best = [(0.0, 0)] + [None] * n
    for end in range(1, n + 1):
        candidate = None
        for length in lengths:
            start = end - length
            if start < 0:
                break
            if best[start] is None:
                continue
            value = log_p.get(letters[start:end])
            if value is None:
                continue
            total = (best[start][0] + value, best[start][1] + 1)
            if candidate is None or total[0] > candidate[0]:
                candidate = total
        best[end] = candidate
    result = best[n]
    if open_end:
        for start in range(max(0, n - lengths[-1]), n):
            if best[start] is None:
                continue
            value = best_prefix.get(letters[start:])
            if value is None:
                continue
            total = (best[start][0] + value, best[start][1] + 1)
            if result is None or total[0] > result[0]:
                result = total
    return result


def rank_bucket(rank: int) -> int:
    """0 for the top 16 words, then one bucket per doubling of the rank, at most 11."""
    return min(11, max(0, int(math.log2(rank + 1)) - 3))


# ---- Featurizer ----

class PrefixFeaturizer:
    """Turns a prefix into hashed sparse features and a vector of handmade features.

    Sparse part: character n-grams (1 to ngram_max) of "^" + prefix with spaces as "_". Each
    n-gram appears untagged and tagged with the index of its segment (0, 1, 2 for 2 or more).
    Also the whole first segment as one token (with "_" when ended), the open segment as one
    token, and the last 1 to 5 characters as suffix tokens.
    Dense part: handmade features, listed in dense_names().
    """

    def __init__(self, hash_bits: int = 18, ngram_max: int = 5, use_words: bool = False, use_lexicon: bool = False):
        self.hash_bits = hash_bits
        self.mask = (1 << hash_bits) - 1
        self.ngram_max = ngram_max
        self.use_words = use_words
        self.use_lexicon = use_lexicon
        self.n_dense = len(self.dense_names())
        self.width = (1 << hash_bits) + self.n_dense

    # -- sparse --
    def _hash(self, text: str) -> int:
        return zlib.crc32(text.encode("ascii")) & self.mask

    def _ngram_ids_ending_at(self, marked: str, position: int, tag: str) -> list[int]:
        ids = []
        for n in range(1, self.ngram_max + 1):
            start = position - n + 1
            if start < 0:
                break
            gram = marked[start:position + 1]
            ids.append(self._hash("*" + gram))
            ids.append(self._hash(tag + gram))
        return ids

    def _end_ids(self, prefix: str) -> list[int]:
        marked = "^" + prefix.replace(" ", "_")
        complete, open_segment = segment_state(prefix)
        first = complete[0] + "_" if complete else open_segment
        ids = [self._hash("W0:" + first)]
        if complete:
            ids.append(self._hash("O:" + open_segment))
            if len(complete) >= 2:
                ids.append(self._hash("W1:" + complete[1] + "_"))
        for n in range(1, 6):
            if n <= len(marked):
                ids.append(self._hash("E:" + marked[-n:]))
        return ids

    def sparse_ids(self, prefix: str) -> list[int]:
        """Hashed feature ids of one prefix, without repeats."""
        marked = "^" + prefix.replace(" ", "_")
        ids = set()
        segment = 0
        for position, character in enumerate(marked):
            ids.update(self._ngram_ids_ending_at(marked, position, str(min(segment, 2))))
            if character == "_":
                segment += 1
        ids.update(self._end_ids(prefix))
        return sorted(ids)

    def stream_sparse_ids(self, stream: str) -> list[list[int]]:
        """sparse_ids(stream[:k]) for k = 1 to len(stream), built incrementally."""
        marked = "^" + stream.replace(" ", "_")
        running = set()
        segment = 0
        rows = []
        for position, character in enumerate(marked):
            running.update(self._ngram_ids_ending_at(marked, position, str(min(segment, 2))))
            if character == "_":
                segment += 1
            if position == 0:
                continue
            rows.append(sorted(running.union(self._end_ids(stream[:position]))))
        return rows

    # -- dense --
    def dense_names(self) -> list[str]:
        names = ["ends_with_space", "spaces_0", "spaces_1", "spaces_2_or_more"]
        length_buckets = [str(n) for n in range(1, 13)] + ["13_16", "17_24", "25_plus"]
        for state in ("open", "ended"):
            names += [f"first_length_{state}_{bucket}" for bucket in length_buckets]
            names += [f"first_parses_and_length_{state}_{bucket}" for bucket in length_buckets]
        names += [f"open_length_after_space_{bucket}" for bucket in ["0", "1", "2", "3", "4", "5", "6", "7", "8", "9_plus"]]
        names += ["first_parses", "open_parses", "every_ended_segment_parses", "share_of_ended_segments_that_parse",
                  "second_parses_closed"]
        names += [f"first_skips_{bucket}" for bucket in ("0", "1", "2", "3_plus")]
        names += ["first_skip_share", "open_skip_share"]
        names += [f"first_vowel_share_{bucket}" for bucket in ("0", "lt20", "lt35", "lt50", "lt65", "ge65")]
        names += ["first_only_initial_letters_2_to_4", "first_has_apostrophe"]
        if self.use_words:
            names += ["first_ended_is_english_word"] + [f"first_ended_english_rank_{b}" for b in range(12)]
            names += ["first_ended_english_word_and_parses"]
            names += ["open_is_english_prefix"] + [f"open_english_prefix_rank_{b}" for b in range(12)]
            names += ["every_ended_segment_is_english_word", "second_ended_is_english_word"]
        if self.use_lexicon:
            names += ["first_lexicon_splits", "first_lexicon_log_p_per_letter", "first_lexicon_words_per_letter",
                      "first_lexicon_one_word_log_p", "first_english_log_rank"]
            names += [f"first_lexicon_log_p_per_letter_{b}" for b in ("gt_m2", "gt_m3", "gt_m4", "gt_m5", "gt_m6", "le_m6")]
        return names

    def dense(self, prefix: str) -> np.ndarray:
        values = np.zeros(self.n_dense, dtype=np.float32)
        index = self._dense_index()
        complete, open_segment = segment_state(prefix)
        first_ended = bool(complete)
        first = complete[0] if complete else open_segment
        state = "ended" if first_ended else "open"

        def put(name, value=1.0):
            values[index[name]] = value

        if prefix.endswith(" "):
            put("ends_with_space")
        put(["spaces_0", "spaces_1", "spaces_2_or_more"][min(len(complete), 2)])
        length = len(first)
        if length:
            bucket = str(length) if length <= 12 else "13_16" if length <= 16 else "17_24" if length <= 24 else "25_plus"
            put(f"first_length_{state}_{bucket}")
            first_parses = benchmark.parses_as_pinyin(first, open_end=not first_ended)
            if first_parses:
                put("first_parses")
                put(f"first_parses_and_length_{state}_{bucket}")
            skips = min_skips(first, open_end=not first_ended)
            put(f"first_skips_{min(skips, 3) if skips < 3 else '3_plus'}")
            put("first_skip_share", skips / length)
            letters = [c for c in first if c != "'"]
            if len(letters) >= 2:
                share = sum(c in VOWELS for c in letters) / len(letters)
                vowel_bucket = "0" if share == 0 else "lt20" if share < 0.2 else "lt35" if share < 0.35 else \
                    "lt50" if share < 0.5 else "lt65" if share < 0.65 else "ge65"
                put(f"first_vowel_share_{vowel_bucket}")
            if 2 <= len(first) <= 4 and all(c in PINYIN_INITIAL_LETTERS for c in first):
                put("first_only_initial_letters_2_to_4")
            if "'" in first:
                put("first_has_apostrophe")
        if first_ended:
            open_length = len(open_segment)
            put(f"open_length_after_space_{open_length if open_length <= 8 else '9_plus'}")
            if open_segment and benchmark.parses_as_pinyin(open_segment, open_end=True):
                put("open_parses")
            if open_segment:
                put("open_skip_share", min_skips(open_segment, open_end=True) / len(open_segment))
            parsed = [benchmark.parses_as_pinyin(segment, open_end=False) if segment else False for segment in complete]
            if all(parsed):
                put("every_ended_segment_parses")
            put("share_of_ended_segments_that_parse", sum(parsed) / len(parsed))
            if len(complete) >= 2 and parsed[1]:
                put("second_parses_closed")
        elif open_segment and benchmark.parses_as_pinyin(open_segment, open_end=True):
            put("open_parses")
        if self.use_words:
            rank, best_prefix = english_rank_tables()
            if first_ended and first in rank:
                put("first_ended_is_english_word")
                put(f"first_ended_english_rank_{rank_bucket(rank[first])}")
                if benchmark.parses_as_pinyin(first, open_end=False):
                    put("first_ended_english_word_and_parses")
            if open_segment and open_segment in best_prefix:
                put("open_is_english_prefix")
                put(f"open_english_prefix_rank_{rank_bucket(best_prefix[open_segment])}")
            if complete and all(segment in rank for segment in complete):
                put("every_ended_segment_is_english_word")
            if len(complete) >= 2 and complete[1] in rank:
                put("second_ended_is_english_word")
        if self.use_lexicon and length:
            letters = first.replace("'", "")
            split = lexicon_split(letters, open_end=not first_ended) if letters else None
            if split is not None:
                per_letter = split[0] / len(letters)
                put("first_lexicon_splits")
                put("first_lexicon_log_p_per_letter", per_letter)
                put("first_lexicon_words_per_letter", split[1] / len(letters))
                if split[1] == 1:
                    put("first_lexicon_one_word_log_p", split[0])
                bucket = "gt_m2" if per_letter > -2 else "gt_m3" if per_letter > -3 else "gt_m4" if per_letter > -4 else \
                    "gt_m5" if per_letter > -5 else "gt_m6" if per_letter > -6 else "le_m6"
                put(f"first_lexicon_log_p_per_letter_{bucket}")
            rank, best_prefix = english_rank_tables()
            found = rank.get(first) if first_ended else best_prefix.get(first)
            if found is not None:
                put("first_english_log_rank", -math.log(found + 50))
        return values

    @lru_cache(maxsize=None)
    def _dense_index(self) -> dict:
        return {name: position for position, name in enumerate(self.dense_names())}

    # -- matrices --
    def stream_matrix(self, streams: list[str]):
        """A CSR matrix with one row per prefix of every stream, in order, and the row ranges."""
        from scipy.sparse import csr_matrix
        indptr = [0]
        indices = []
        data = []
        ranges = []
        base = 1 << self.hash_bits
        for stream in streams:
            start = len(indptr) - 1
            sparse_rows = self.stream_sparse_ids(stream)
            for k, ids in enumerate(sparse_rows, start=1):
                dense = self.dense(stream[:k])
                nonzero = np.flatnonzero(dense)
                indices.extend(ids)
                data.extend([1.0] * len(ids))
                indices.extend((base + nonzero).tolist())
                data.extend(dense[nonzero].tolist())
                indptr.append(len(indices))
            ranges.append((start, len(indptr) - 1))
        matrix = csr_matrix((np.array(data, dtype=np.float32), np.array(indices, dtype=np.int64), np.array(indptr, dtype=np.int64)),
                            shape=(len(indptr) - 1, self.width))
        return matrix, ranges


# ---- Training rows ----

def held_out_mask(cases: list[dict], share: float = HELD_OUT_SHARE, salt: str = "held-out") -> np.ndarray:
    """True for cases whose source falls in the held-out share, by a fixed hash of the source."""
    return np.array([(zlib.crc32((salt + case["source"]).encode("utf-8")) % 1000) < share * 1000 for case in cases])


def training_length(stream: str) -> int:
    """The prefixes a detector trains on: k = 1 to max(second space, 10). The scorer reads no
    later prefix, and in the app the language is fixed once the first word has ended."""
    return min(len(stream), max(benchmark.second_space_k(stream), 10))


def prefix_weights(stream: str, first_space_weight: float, late_weight: float = 1.0) -> np.ndarray:
    """One weight per prefix: 1, first_space_weight at the first space, late_weight after the
    second space."""
    weights = np.ones(len(stream), dtype=np.float64)
    first = benchmark.first_space_k(stream)
    second = benchmark.second_space_k(stream)
    weights[second:] = late_weight
    weights[first - 1] = first_space_weight
    return weights


def training_rows(featurizer: "PrefixFeaturizer", cases: list[dict], first_space_weight: float):
    """The CSR matrix, labels and weights of the training prefixes of these cases."""
    streams = [case["stream"][:training_length(case["stream"])] for case in cases]
    matrix, ranges = featurizer.stream_matrix(streams)
    labels = np.concatenate([np.full(len(s), case["language"] == "zh", dtype=np.int8) for s, case in zip(streams, cases)])
    weights = np.concatenate([prefix_weights(s, first_space_weight) for s in streams])
    return matrix, labels, weights, ranges


def to_probability(logit: float) -> float:
    return 1.0 / (1.0 + math.exp(-logit / SCORE_TEMPERATURE))


# ---- Logistic regression ----

LR_SETTINGS = {"hash_bits": 18, "ngram_max": 5, "use_words": False, "use_lexicon": False, "C": 1.0, "first_space_weight": 4.0}


def fit_logistic(matrix, labels, weights, C: float):
    from sklearn.linear_model import LogisticRegression
    model = LogisticRegression(C=C, solver="liblinear", max_iter=200, random_state=0)
    model.fit(matrix, labels, sample_weight=weights)
    return model.coef_[0].astype(np.float64), float(model.intercept_[0])


class DiscriminativeLR(Detector):
    name = "discriminative_lr"
    settings = LR_SETTINGS

    def fit(self, dev_cases):
        settings = self.settings
        self.featurizer = featurizer_for(settings)
        matrix, labels, weights, _ = training_rows(self.featurizer, dev_cases, settings["first_space_weight"])
        coef, intercept = fit_logistic(matrix, labels, weights, settings["C"])
        # The app would ship float16 weights, so score with float16-rounded weights.
        self.coef = coef.astype(np.float16).astype(np.float64)
        self.intercept = float(np.float16(intercept))
        self.base = 1 << settings["hash_bits"]

    def logit(self, prefix: str) -> float:
        ids = self.featurizer.sparse_ids(prefix)
        dense = self.featurizer.dense(prefix)
        return float(self.coef[ids].sum() + dense @ self.coef[self.base:] + self.intercept)

    def p_chinese(self, prefix):
        return to_probability(self.logit(prefix))

    def size_bytes(self):
        return int(self.coef.size * 2 + 2 + table_bytes(self.settings))


def syllable_table_bytes() -> int:
    return len("\n".join(sorted(benchmark.pinyin_syllables())).encode("utf-8"))


def featurizer_for(settings: dict) -> "PrefixFeaturizer":
    return PrefixFeaturizer(settings["hash_bits"], settings["ngram_max"], settings["use_words"], settings.get("use_lexicon", False))


def table_bytes(settings: dict) -> int:
    """The syllable table, plus the English word list (its order gives the rank) and the Pinyin
    word list with one log P byte per word, when the settings use them."""
    total = syllable_table_bytes()
    if settings["use_words"] or settings.get("use_lexicon", False):
        total += benchmark.ENGLISH_WORDS_FILE.stat().st_size
    if settings.get("use_lexicon", False):
        total += pinyin_lexicon_bytes()
    return total


# ---- Gradient-boosted trees (LightGBM) ----

GBDT_SETTINGS = {"hash_bits": 18, "ngram_max": 5, "use_words": False, "use_lexicon": False, "num_leaves": 31, "learning_rate": 0.1,
                 "max_rounds": 3000, "patience": 100, "min_data_in_leaf": 20, "feature_fraction": 0.5,
                 "lambda_l2": 1.0, "first_space_weight": 4.0, "seed": 20261205, "threads": 4}


def lightgbm_parameters(settings: dict) -> dict:
    return {"objective": "binary", "learning_rate": settings["learning_rate"], "num_leaves": settings["num_leaves"],
            "min_data_in_leaf": settings["min_data_in_leaf"], "feature_fraction": settings["feature_fraction"],
            "lambda_l2": settings["lambda_l2"], "seed": settings["seed"], "num_threads": settings["threads"],
            "deterministic": True, "force_row_wise": True, "verbose": -1}


def fit_lightgbm(matrix, labels, weights, held, settings: dict):
    """Trains on the rows outside `held` and stops early on the weighted log loss of `held`."""
    import lightgbm
    parameters = lightgbm_parameters(settings)
    train = lightgbm.Dataset(matrix[~held], labels[~held], weight=weights[~held], params={"verbose": -1})
    valid = lightgbm.Dataset(matrix[held], labels[held], weight=weights[held], reference=train)
    booster = lightgbm.train(parameters, train, num_boost_round=settings["max_rounds"], valid_sets=[valid],
                             callbacks=[lightgbm.early_stopping(settings["patience"], verbose=False)])
    return booster


def lightgbm_tree_bytes(booster) -> int:
    """Bytes to ship the trees: per split node a feature id (4), a float16 threshold (2) and two
    child indices (2 each); per leaf a float16 value (2)."""
    total = 0
    for tree in booster.dump_model()["tree_info"]:
        leaves = tree["num_leaves"]
        total += (leaves - 1) * 10 + leaves * 2
    return total


class CompiledTrees:
    """The LightGBM trees as flat arrays, walked with numpy. LightGBM's own predict() costs 2 to
    34 ms for one sparse row, so p_chinese() walks the trees itself. A leaf points to itself, so
    every tree reaches its leaf after `depth` steps. The raw score is the sum of the leaf values."""

    def __init__(self, booster, num_iteration: int):
        dump = booster.dump_model(num_iteration=num_iteration)
        feature, threshold, left, right, value, roots, depths = [], [], [], [], [], [], []

        def add(node, depth):
            index = len(feature)
            feature.append(-1)
            threshold.append(math.inf)
            left.append(index)
            right.append(index)
            value.append(0.0)
            if "split_feature" not in node:
                value[index] = float(node["leaf_value"])
                depths.append(depth)
                return index
            if node["decision_type"] != "<=" or node["missing_type"] not in ("None", "NaN"):
                raise ValueError(f"unsupported split {node['decision_type']!r} with missing type {node['missing_type']!r}")
            feature[index] = int(node["split_feature"])
            threshold[index] = float(node["threshold"])
            left[index] = add(node["left_child"], depth + 1)
            right[index] = add(node["right_child"], depth + 1)
            return index

        for tree in dump["tree_info"]:
            roots.append(add(tree["tree_structure"], 0))
        used = sorted({f for f in feature if f >= 0})
        self.slot = {f: position + 1 for position, f in enumerate(used)}  # slot 0 is always 0
        self.compact = np.array([self.slot.get(f, 0) for f in feature], dtype=np.int64)
        self.threshold = np.array(threshold, dtype=np.float64)
        self.left = np.array(left, dtype=np.int64)
        self.right = np.array(right, dtype=np.int64)
        self.value = np.array(value, dtype=np.float64)
        self.roots = np.array(roots, dtype=np.int64)
        self.depth = max(depths)
        self.width = len(used) + 1

    def raw_score(self, features: dict) -> float:
        """features: column -> value; absent columns are 0, as in the training CSR matrix."""
        x = np.zeros(self.width)
        for column, number in features.items():
            slot = self.slot.get(column)
            if slot is not None:
                x[slot] = number
        node = self.roots
        for _ in range(self.depth):
            node = np.where(x[self.compact[node]] <= self.threshold[node], self.left[node], self.right[node])
        return float(self.value[node].sum())


def rows_held_out(cases: list[dict], ranges, salt: str) -> np.ndarray:
    held_cases = held_out_mask(cases, HELD_OUT_SHARE, salt)
    return np.concatenate([np.full(end - start, flag) for (start, end), flag in zip(ranges, held_cases)])


class DiscriminativeGBDT(Detector):
    name = "discriminative_gbdt"
    settings = GBDT_SETTINGS

    def fit(self, dev_cases):
        settings = self.settings
        self.featurizer = featurizer_for(settings)
        matrix, labels, weights, ranges = training_rows(self.featurizer, dev_cases, settings["first_space_weight"])
        held = rows_held_out(dev_cases, ranges, "gbdt")
        self.booster = fit_lightgbm(matrix, labels, weights, held, settings)
        self.rounds = self.booster.best_iteration
        self.base = 1 << settings["hash_bits"]
        self.trees = CompiledTrees(self.booster, self.rounds)

    def logit(self, prefix: str) -> float:
        ids = self.featurizer.sparse_ids(prefix)
        dense = self.featurizer.dense(prefix)
        nonzero = np.flatnonzero(dense)
        features = dict.fromkeys(ids, 1.0)
        for position in nonzero:
            features[self.base + int(position)] = float(dense[position])
        return self.trees.raw_score(features)

    def p_chinese(self, prefix):
        return to_probability(self.logit(prefix))

    def size_bytes(self):
        return int(lightgbm_tree_bytes(self.booster) + table_bytes(self.settings))


class DiscriminativeGBDTLexicon(DiscriminativeGBDT):
    """The tree model with two more groups of handmade features: the frequency rank of the
    first segment in the English word list, and the best split of the first segment into
    words of Shared/pinyin-dictionary.txt with their log probability."""
    name = "discriminative_gbdt_lex"
    settings = dict(GBDT_SETTINGS, use_words=True, use_lexicon=True)


# ---- Character GRU ----

GRU_SYMBOLS = "abcdefghijklmnopqrstuvwxyz' "
GRU_SYMBOL_ID = {character: index + 1 for index, character in enumerate(GRU_SYMBOLS)}  # 0 pads
GRU_SETTINGS = {"hidden": 64, "embed": 16, "extra_inputs": True, "max_epochs": 80, "patience": 8,
                "learning_rate": 3e-3, "batch_size": 64, "first_space_weight": 4.0, "seed": 20261205, "threads": 4,
                "dropout": 0.0, "weight_decay": 0.0}
GRU_EXTRA = 2


def gru_extra(prefix: str) -> tuple[float, float]:
    """The Pinyin state of the current segment after the last typed character: it parses (1/0),
    and the fewest dropped letters for a parse, capped at 3, over 3. An ended segment (prefix
    ends with a space) must parse with whole syllables."""
    ended = prefix.endswith(" ")
    segment = benchmark.current_segment(prefix)
    if not segment:
        return 0.0, 0.0
    parses = benchmark.parses_as_pinyin(segment, open_end=not ended)
    skips = min_skips(segment, open_end=not ended)
    return (1.0 if parses else 0.0), min(skips, 3) / 3.0


def gru_stream_arrays(stream: str, extra_inputs: bool) -> tuple[np.ndarray, np.ndarray]:
    ids = np.array([GRU_SYMBOL_ID[c] for c in stream], dtype=np.int64)
    extra = np.zeros((len(stream), GRU_EXTRA), dtype=np.float32)
    if extra_inputs:
        for k in range(1, len(stream) + 1):
            extra[k - 1] = gru_extra(stream[:k])
    return ids, extra


def make_gru_module(settings: dict):
    import torch
    from torch import nn

    class TinyGRU(nn.Module):
        def __init__(self):
            super().__init__()
            self.embed = nn.Embedding(len(GRU_SYMBOLS) + 1, settings["embed"])
            self.gru = nn.GRU(settings["embed"] + GRU_EXTRA, settings["hidden"], batch_first=True)
            self.out = nn.Linear(settings["hidden"], 1)
            # Dropout acts only in training; the numpy inference in DiscriminativeGRU has none.
            self.drop = nn.Dropout(settings.get("dropout", 0.0))

        def forward(self, ids, extra):
            hidden, _ = self.gru(torch.cat([self.drop(self.embed(ids)), extra], dim=-1))
            return self.out(self.drop(hidden)).squeeze(-1)

    return TinyGRU()


def gru_batch_tensors(cases: list[dict], settings: dict):
    """Padded arrays of the training prefixes: ids, extra inputs, weights (0 on padding), labels."""
    streams = [case["stream"][:training_length(case["stream"])] for case in cases]
    length = max(len(s) for s in streams)
    ids = np.zeros((len(streams), length), dtype=np.int64)
    extra = np.zeros((len(streams), length, GRU_EXTRA), dtype=np.float32)
    weights = np.zeros((len(streams), length), dtype=np.float32)
    for row, stream in enumerate(streams):
        stream_ids, stream_extra = gru_stream_arrays(stream, settings["extra_inputs"])
        ids[row, :len(stream)] = stream_ids
        extra[row, :len(stream)] = stream_extra
        weights[row, :len(stream)] = prefix_weights(stream, settings["first_space_weight"])
    labels = np.array([case["language"] == "zh" for case in cases], dtype=np.float32)
    return ids, extra, weights, labels


def train_gru(cases: list[dict], settings: dict, log=None):
    """Trains on the cases outside the held-out share; keeps the epoch with the lowest held-out
    weighted log loss. Returns the module and the number of epochs run."""
    import copy
    import torch
    torch.manual_seed(settings["seed"])
    torch.set_num_threads(settings["threads"])
    rng = np.random.default_rng(settings["seed"])
    ids, extra, weights, labels = gru_batch_tensors(cases, settings)
    held = held_out_mask(cases, HELD_OUT_SHARE, "gru")
    t_ids, t_extra, t_weights = torch.from_numpy(ids), torch.from_numpy(extra), torch.from_numpy(weights)
    t_labels = torch.from_numpy(labels)[:, None].expand(-1, ids.shape[1])
    module = make_gru_module(settings)
    optimizer = torch.optim.Adam(module.parameters(), lr=settings["learning_rate"], weight_decay=settings.get("weight_decay", 0.0))
    loss_function = torch.nn.BCEWithLogitsLoss(reduction="none")
    train_rows = np.flatnonzero(~held)
    held_rows = torch.from_numpy(np.flatnonzero(held))

    def held_loss():
        module.eval()
        with torch.no_grad():
            logits = module(t_ids[held_rows], t_extra[held_rows])
            losses = loss_function(logits, t_labels[held_rows]) * t_weights[held_rows]
            value = float(losses.sum() / t_weights[held_rows].sum())
        module.train()
        return value

    best, best_state, best_epoch, waited = math.inf, None, 0, 0
    for epoch in range(1, settings["max_epochs"] + 1):
        order = rng.permutation(train_rows)
        for start in range(0, len(order), settings["batch_size"]):
            batch = torch.from_numpy(order[start:start + settings["batch_size"]])
            logits = module(t_ids[batch], t_extra[batch])
            losses = loss_function(logits, t_labels[batch]) * t_weights[batch]
            loss = losses.sum() / t_weights[batch].sum()
            optimizer.zero_grad()
            loss.backward()
            torch.nn.utils.clip_grad_norm_(module.parameters(), 1.0)
            optimizer.step()
        value = held_loss()
        if log:
            log(f"epoch {epoch}: held-out loss {value:.5f}")
        if value < best - 1e-6:
            best, best_state, best_epoch, waited = value, copy.deepcopy(module.state_dict()), epoch, 0
        else:
            waited += 1
            if waited >= settings["patience"]:
                break
    module.load_state_dict(best_state)
    return module, best_epoch, best


def sigmoid(values):
    return 1.0 / (1.0 + np.exp(-values))


class DiscriminativeGRU(Detector):
    name = "discriminative_gru"
    # Dropout 0.2 won the out-of-fold tuning on dev (see discriminative_work/log_gru_drop.txt).
    settings = dict(GRU_SETTINGS, dropout=0.2)

    def fit(self, dev_cases):
        module, self.epochs, self.held_loss = train_gru(dev_cases, self.settings)
        self.load_module(module)

    def load_module(self, module):
        """Copies the weights into numpy, rounded to float16 as the app would ship them."""
        state = {key: value.detach().numpy().astype(np.float16).astype(np.float64) for key, value in module.state_dict().items()}
        self.parameter_count = int(sum(value.size for value in state.values()))
        embed = self.settings["embed"]
        w_ih = state["gru.weight_ih_l0"]
        self.symbol_table = state["embed.weight"] @ w_ih[:, :embed].T + state["gru.bias_ih_l0"]
        self.w_extra = w_ih[:, embed:]
        self.w_hh = state["gru.weight_hh_l0"]
        self.b_hh = state["gru.bias_hh_l0"]
        self.w_out = state["out.weight"][0]
        self.b_out = float(state["out.bias"][0])
        self.hidden = self.settings["hidden"]
        self.cache_prefix, self.cache_state = "", np.zeros(self.hidden)

    def step(self, state: np.ndarray, prefix: str) -> np.ndarray:
        """The hidden state after the last character of prefix, from the state before it."""
        h = self.hidden
        inputs = self.symbol_table[GRU_SYMBOL_ID[prefix[-1]]]
        if self.settings["extra_inputs"]:
            inputs = inputs + self.w_extra @ np.array(gru_extra(prefix))
        recurrent = self.w_hh @ state + self.b_hh
        reset = sigmoid(inputs[:h] + recurrent[:h])
        update = sigmoid(inputs[h:2 * h] + recurrent[h:2 * h])
        candidate = np.tanh(inputs[2 * h:] + reset * recurrent[2 * h:])
        return (1.0 - update) * candidate + update * state

    def state_of(self, prefix: str) -> np.ndarray:
        # The runner asks for k = 1, 2, ... of one stream in order, so one cached state usually
        # suffices. The same prefix always gets the same steps in the same order.
        if prefix[:-1] == self.cache_prefix:
            state = self.step(self.cache_state, prefix)
        else:
            state = np.zeros(self.hidden)
            for end in range(1, len(prefix) + 1):
                state = self.step(state, prefix[:end])
        self.cache_prefix, self.cache_state = prefix, state
        return state

    def logit(self, prefix: str) -> float:
        return float(self.w_out @ self.state_of(prefix) + self.b_out)

    def p_chinese(self, prefix):
        return to_probability(self.logit(prefix))

    def size_bytes(self):
        tables = syllable_table_bytes() if self.settings["extra_inputs"] else 0
        return int(self.parameter_count * 2 + tables)

