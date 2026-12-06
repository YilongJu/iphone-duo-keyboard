"""Character n-gram detectors: one letter model for English streams and one for Pinyin streams.

Each model predicts the next typed symbol from the n - 1 symbols before it. The symbols are the
letters a-z, the apostrophe and the space. A start symbol "^" stands before the first letter of
every stream, so the models learn how sentences begin.

The score of a prefix is the log-likelihood ratio log P_pinyin(prefix) - log P_english(prefix),
plus a prior. p = sigmoid((ratio + prior) / temperature). The scorer uses only the order of p, so
the prior and the temperature change only the fixed point p >= 0.5.

Training text, per variant:
- dev streams of the language (the cases passed to fit),
- external English: wordfreq words sampled by frequency, joined into pseudo-sentences,
- external Pinyin: Shared/pinyin-dictionary.txt words sampled by frequency, typed as whole
  clauses, word by word, or as syllable initials.

Smoothing: interpolated modified Kneser-Ney (Chen and Goodman 1998) or interpolated Witten-Bell.
The trained model is written in backoff form: a log probability per kept n-gram and a log backoff
weight per context. Pruning drops n-grams by relative entropy (Stolcke 1998). Quantisation maps
each order's log probabilities and log backoff weights to 256 levels found by 1-D k-means.

size_bytes() is the length of a real binary file: a sorted-array trie (symbol byte, probability
code, backoff code, first-child index per entry) plus the float32 codebooks. The detector decodes
that file again and scores from the decoded tables, so the shipped model and the scored model are
the same.
"""
import math
import random
import re
import struct
from collections import Counter, defaultdict

import numpy as np

import benchmark
from detectors.base import Detector

BOS = "^"
ALPHABET = "abcdefghijklmnopqrstuvwxyz' "
SYMBOLS = BOS + ALPHABET
SYMBOL_ID = {symbol: index for index, symbol in enumerate(SYMBOLS)}
STREAM_CAP = benchmark.STREAM_MAX_LENGTH

REPOSITORY = benchmark.HERE.parent.parent
PINYIN_DICTIONARY = REPOSITORY / "Shared" / "pinyin-dictionary.txt"
ENGLISH_TOKEN = re.compile(r"[a-z]+('[a-z]+)?")
TRAINING_TEXT = re.compile(r"\^[a-z' ]+")

# KenLM uses these discounts when a count-of-counts is zero (lmplz --discount_fallback).
# A zero count-of-counts happens only at orders with very few distinct n-grams, such as unigrams.
KENLM_DISCOUNT_FALLBACK = (0.5, 1.0, 1.5)


# ---- External text ----

def _cap_words(words: list[str]) -> str:
    """Joins words with spaces and adds the final space, as the benchmark streams do. A text over
    40 characters is cut after its last space within 40 characters."""
    text = " ".join(words) + " "
    if len(text) <= STREAM_CAP:
        return text
    cut = text.rfind(" ", 0, STREAM_CAP)
    return text[:cut + 1] if cut > 0 else text[:STREAM_CAP]


_EXTERNAL_CACHE: dict = {}


def external_english(sentences: int, alpha: float, seed: int, top_words: int = 100000) -> list[str]:
    """Pseudo-sentences of 3 to 12 wordfreq English words, sampled by frequency ** alpha."""
    key = ("en", sentences, alpha, seed, top_words)
    if key not in _EXTERNAL_CACHE:
        import wordfreq
        frequencies = wordfreq.get_frequency_dict("en", wordlist="best")
        ranked = sorted(((word, value) for word, value in frequencies.items() if ENGLISH_TOKEN.fullmatch(word)),
                        key=lambda item: -item[1])[:top_words]
        words = [word for word, _ in ranked]
        weights = np.array([value for _, value in ranked]) ** alpha
        cumulative = np.cumsum(weights / weights.sum())
        rng = random.Random(seed)
        texts = []
        for _ in range(sentences):
            length = rng.randint(3, 12)
            picks = np.searchsorted(cumulative, [rng.random() for _ in range(length)], side="right")
            texts.append(_cap_words([words[min(index, len(words) - 1)] for index in picks]))
        _EXTERNAL_CACHE[key] = texts
    return _EXTERNAL_CACHE[key]


def _pinyin_entries():
    key = ("dictionary",)
    if key not in _EXTERNAL_CACHE:
        entries = []
        for line in PINYIN_DICTIONARY.read_text(encoding="utf-8").splitlines():
            fields = line.split("\t")
            if len(fields) != 3:
                raise ValueError(f"{PINYIN_DICTIONARY}: expected pinyin<TAB>hanzi<TAB>frequency, got {line!r}")
            syllables = fields[0].split()
            if not syllables or not all(re.fullmatch(r"[a-z]+", syllable) for syllable in syllables):
                raise ValueError(f"{PINYIN_DICTIONARY}: unexpected pinyin {fields[0]!r}")
            entries.append((syllables, float(fields[2])))
        _EXTERNAL_CACHE[key] = entries
    return _EXTERNAL_CACHE[key]


def external_pinyin(streams: int, alpha: float, seed: int, style_shares=(0.64, 0.23, 0.13)) -> list[str]:
    """Pseudo-clauses of dictionary words sampled by frequency ** alpha.

    style_shares gives the share of three typing styles, close to the dev category mix:
    a whole clause with no spaces, a clause typed word by word with a space after each word,
    and the first letter of each syllable of a 2 to 4 syllable phrase."""
    key = ("zh", streams, alpha, seed, style_shares)
    if key not in _EXTERNAL_CACHE:
        entries = _pinyin_entries()
        weights = np.array([frequency for _, frequency in entries]) ** alpha
        cumulative = np.cumsum(weights / weights.sum())
        rng = random.Random(seed)

        def sample(count):
            picks = np.searchsorted(cumulative, [rng.random() for _ in range(count)], side="right")
            return [entries[min(index, len(entries) - 1)][0] for index in picks]

        texts = []
        clause_share, word_share, _ = style_shares
        for _ in range(streams):
            roll = rng.random()
            if roll < clause_share:
                letters = "".join("".join(syllables) for syllables in sample(rng.randint(1, 6)))
                texts.append(letters + " " if len(letters) < STREAM_CAP else letters[:STREAM_CAP])
            elif roll < clause_share + word_share:
                texts.append(_cap_words(["".join(syllables) for syllables in sample(rng.randint(2, 7))]))
            else:
                syllables = [syllable for word in sample(4) for syllable in word]
                texts.append("".join(syllable[0] for syllable in syllables[:rng.randint(2, 4)]) + " ")
        _EXTERNAL_CACHE[key] = texts
    return _EXTERNAL_CACHE[key]


def slipped_copies(dev_cases: list[dict], copies: int, seed: int, first_segment_only: bool = False) -> tuple[list[str], list[str]]:
    """Copies of the clean dev streams with one keyboard slip in the first segment, made with the
    letter operators of scripts/typing-evaluation/keyboard_noise.py. The benchmark built its slip
    cases with the same operators, so a gain from these copies can overstate the gain on real typing."""
    import sys
    sys.dont_write_bytecode = True
    path = str(REPOSITORY / "scripts" / "typing-evaluation")
    if path not in sys.path:
        sys.path.insert(0, path)
    import keyboard_noise
    operators = [keyboard_noise.LETTER_OPERATORS[key] for key in sorted(keyboard_noise.LETTER_OPERATORS)]
    english, pinyin = [], []
    for case in dev_cases:
        if case["category"] not in ("en_tatoeba", "en_domain", "zh_clause"):
            continue
        rng = random.Random(f"{seed}-{case['id']}")
        stream = case["stream"]
        segment = stream.split(" ", 1)[0]
        rest = stream[len(segment):]
        made = 0
        for _ in range(4 * copies):
            if made == copies:
                break
            slipped = rng.choice(operators)(segment, rng)
            if slipped is None or not re.fullmatch(r"[a-z']+", slipped):
                continue
            if first_segment_only:
                # Only the slipped first segment and the space after it, so the rest of the
                # sentence is not counted again.
                text = slipped + (" " if rest else "")
            else:
                text = slipped + rest
            text = text if len(text) <= STREAM_CAP else _cap_words(text.split())
            (pinyin if case["language"] == "zh" else english).append(text)
            made += 1
    return english, pinyin


# ---- Counting ----

def count_raw(texts: list[str], order: int) -> list[dict]:
    """raw[j] maps each j-gram to how often it ends at a predicted position (j = 1..order).
    Every text starts with BOS; BOS is a context only and is never predicted."""
    for text in texts:
        if not TRAINING_TEXT.fullmatch(text):
            raise ValueError(f"training text {text!r} must be BOS followed by a-z, apostrophe and space")
    joined = "\n".join(texts)
    length = len(joined)
    raw = [None]
    for j in range(1, order + 1):
        counts = Counter(map(joined.__getitem__, map(slice, range(0, length - j + 1), range(j, length + 1))))
        raw.append({gram: value for gram, value in counts.items() if "\n" not in gram and gram[-1] != BOS})
    return raw


def merge_raw(bundles: list[list[dict]], order: int) -> list[dict]:
    merged = [None]
    for j in range(1, order + 1):
        total = Counter()
        for bundle in bundles:
            total.update(bundle[j])
        merged.append(dict(total))
    return merged


# ---- Training ----

def _kn_discounts(counts) -> tuple[float, float, float]:
    histogram = Counter(value for value in counts if value <= 4)
    n1, n2, n3, n4 = (histogram[index] for index in (1, 2, 3, 4))
    if min(n1, n2, n3, n4) == 0:
        return KENLM_DISCOUNT_FALLBACK
    y = n1 / (n1 + 2 * n2)
    discounts = (1 - 2 * y * n2 / n1, 2 - 3 * y * n3 / n2, 3 - 4 * y * n4 / n3)
    if not all(0 < value < limit for value, limit in zip(discounts, (1, 2, 3))):
        return KENLM_DISCOUNT_FALLBACK
    return discounts


def _discount(count: int, discounts) -> float:
    if count <= 0:
        return 0.0
    return discounts[min(count, 3) - 1]


class BackoffModel:
    """A character model in backoff form: prob[gram] = ln P(last symbol | the symbols before it),
    bow[context] = ln backoff weight. Unigrams cover the 28 predicted symbols."""

    def __init__(self, order: int, prob: dict, bow: dict):
        self.order = order
        self.prob = prob
        self.bow = bow
        self.history = order - 1

    def logp(self, history: str, symbol: str) -> float:
        context = history[-self.history:] if self.history else ""
        prob, bow = self.prob, self.bow
        total = 0.0
        while True:
            value = prob.get(context + symbol)
            if value is not None:
                return total + value
            weight = bow.get(context)
            if weight is not None:
                total += weight
            context = context[1:]

    def counts(self) -> list[int]:
        per_order = [0] * (self.order + 1)
        for gram in self.prob:
            per_order[len(gram)] += 1
        return per_order[1:]


def train(raw: list[dict], order: int, smoothing: str) -> BackoffModel:
    if smoothing == "kn":
        adjusted = [None] * (order + 1)
        adjusted[order] = raw[order]
        for j in range(order - 1, 0, -1):
            continuation = Counter(gram[1:] for gram in raw[j + 1])
            for gram, value in raw[j].items():
                if gram[0] == BOS:
                    continuation[gram] = value
            if set(continuation) != set(raw[j]):
                raise AssertionError(f"order {j}: continuation counts and raw counts cover different n-grams")
            adjusted[j] = continuation
    elif smoothing == "wb":
        adjusted = raw
    else:
        raise ValueError(f"unknown smoothing {smoothing!r}")

    prob, bow = {}, {}
    unigrams = adjusted[1]
    total = sum(unigrams.values())
    if smoothing == "kn":
        discounts = _kn_discounts(unigrams.values())
        mass = sum(_discount(value, discounts) for value in unigrams.values()) / total
        for symbol in ALPHABET:
            count = unigrams.get(symbol, 0)
            prob[symbol] = math.log(max(count - _discount(count, discounts), 0.0) / total + mass / len(ALPHABET))
    else:
        types = len(unigrams)
        for symbol in ALPHABET:
            prob[symbol] = math.log((unigrams.get(symbol, 0) + types / len(ALPHABET)) / (total + types))

    for j in range(2, order + 1):
        by_context = defaultdict(list)
        for gram, value in adjusted[j].items():
            by_context[gram[:-1]].append((gram[-1], value))
        discounts = _kn_discounts(adjusted[j].values()) if smoothing == "kn" else None
        for context, items in by_context.items():
            context_total = sum(value for _, value in items)
            if smoothing == "kn":
                held = sum(_discount(value, discounts) for _, value in items)
                gamma = held / context_total
                for symbol, value in items:
                    lower = math.exp(prob[context[1:] + symbol])
                    prob[context + symbol] = math.log((value - _discount(value, discounts)) / context_total + gamma * lower)
            else:
                types = len(items)
                gamma = types / (context_total + types)
                for symbol, value in items:
                    lower = math.exp(prob[context[1:] + symbol])
                    prob[context + symbol] = math.log(value / (context_total + types) + gamma * lower)
            bow[context] = math.log(gamma)
    return BackoffModel(order, prob, bow)


# ---- Pruning ----

def _recompute_backoffs(model: BackoffModel) -> None:
    """Sets every backoff weight so each context's distribution sums to 1 over the 28 symbols."""
    children = defaultdict(list)
    for gram in model.prob:
        if len(gram) >= 2:
            children[gram[:-1]].append(gram[-1])
    new_bow = {}
    model.bow = new_bow
    # Shorter contexts first: P(w | context[1:]) needs the backoff weights of shorter contexts.
    for context in sorted(children, key=len):
        kept_mass = sum(math.exp(model.prob[context + symbol]) for symbol in children[context])
        lower_mass = sum(math.exp(model.logp(context[1:], symbol)) for symbol in children[context])
        numerator, denominator = 1.0 - kept_mass, 1.0 - lower_mass
        if denominator <= 1e-9 or numerator <= 1e-12:
            # Every symbol has its own entry after this context, so the weight is never used.
            continue
        new_bow[context] = math.log(numerator / denominator)


def prune(model: BackoffModel, raw: list[dict], threshold: float) -> None:
    """Stolcke relative-entropy pruning, highest order first. An n-gram that is the context of a
    kept longer n-gram stays. Each n-gram's entropy loss is computed as if it alone were removed.
    The context weight P(h) is the share of predicted symbols that follow context h."""
    if threshold <= 0:
        return
    total_tokens = sum(raw[1].values())
    for j in range(model.order, 1, -1):
        context_count = Counter()
        for gram, value in raw[j].items():
            context_count[gram[:-1]] += value
        longer_contexts = {gram[:-1] for gram in model.prob if len(gram) == j + 1}
        by_context = defaultdict(list)
        for gram in model.prob:
            if len(gram) == j:
                by_context[gram[:-1]].append(gram[-1])
        removed = []
        for context, symbols in by_context.items():
            weight = context_count[context] / total_tokens
            p = {symbol: math.exp(model.prob[context + symbol]) for symbol in symbols}
            q = {symbol: math.exp(model.logp(context[1:], symbol)) for symbol in symbols}
            numerator = 1.0 - sum(p.values())
            denominator = 1.0 - sum(q.values())
            old_bow = numerator / denominator if denominator > 1e-9 and numerator > 1e-12 else None
            for symbol in symbols:
                gram = context + symbol
                if gram in longer_contexts:
                    continue
                new_numerator = numerator + p[symbol]
                new_denominator = denominator + q[symbol]
                new_bow = new_numerator / new_denominator
                loss = p[symbol] * (math.log(q[symbol]) + math.log(new_bow) - math.log(p[symbol]))
                if old_bow is not None:
                    loss += numerator * (math.log(new_bow) - math.log(old_bow))
                if -weight * loss < threshold:
                    removed.append(gram)
        for gram in removed:
            del model.prob[gram]
        _recompute_backoffs(model)


# ---- Quantisation and the binary file ----

def kmeans_codebook(values: np.ndarray, levels: int, iterations: int = 40) -> np.ndarray:
    unique = np.unique(values)
    if unique.size <= levels:
        return unique.astype(np.float32)
    centers = np.quantile(values, (np.arange(levels) + 0.5) / levels)
    for _ in range(iterations):
        centers = np.unique(centers)
        edges = (centers[1:] + centers[:-1]) / 2
        assignment = np.searchsorted(edges, values)
        sums = np.bincount(assignment, weights=values, minlength=centers.size)
        sizes = np.bincount(assignment, minlength=centers.size)
        moved = np.where(sizes > 0, sums / np.maximum(sizes, 1), centers)
        if np.allclose(moved, centers):
            break
        centers = moved
    return np.unique(centers.astype(np.float32))


def _encode(values: np.ndarray, codebook: np.ndarray) -> np.ndarray:
    edges = (codebook[1:].astype(np.float64) + codebook[:-1]) / 2
    return np.searchsorted(edges, values).astype(np.uint8)


def _key(gram: str) -> tuple:
    return tuple(SYMBOL_ID[symbol] for symbol in gram)


def serialise(model: BackoffModel, bits: int | None) -> bytes:
    """A sorted-array trie. Per order: symbol bytes, probability codes, and for orders below the
    highest, backoff codes and first-child indexes (count + 1 of them, 2 to 4 bytes each).
    bits=8 stores 8-bit codes and per-order float32 codebooks; bits=None stores float32 values."""
    order = model.order
    grams = [[] for _ in range(order + 1)]
    grams[1] = [BOS] + list(ALPHABET)
    for gram in model.prob:
        if len(gram) >= 2:
            grams[len(gram)].append(gram)
    # A context with a backoff weight but no entry of its own cannot be stored.
    for context in model.bow:
        if context != BOS and context not in model.prob:
            raise AssertionError(f"context {context!r} has a backoff weight but no entry")
    for j in range(1, order + 1):
        grams[j].sort(key=_key)
    parts = [b"CNG1", struct.pack("<BB", order, 0 if bits is None else bits)]
    parts.append(struct.pack(f"<{order}I", *(len(grams[j]) for j in range(1, order + 1))))
    for j in range(1, order + 1):
        entries = grams[j]
        probabilities = np.array([model.prob.get(gram, 0.0) for gram in entries])
        backoffs = np.array([model.bow.get(gram, 0.0) for gram in entries])
        symbols = np.array([SYMBOL_ID[gram[-1]] for gram in entries], dtype=np.uint8)
        parts.append(symbols.tobytes())
        if bits is None:
            parts.append(probabilities.astype("<f4").tobytes())
            if j < order:
                parts.append(backoffs.astype("<f4").tobytes())
        else:
            prob_values = probabilities[[gram != BOS for gram in entries]]
            prob_book = kmeans_codebook(prob_values, 2 ** bits)
            parts.append(struct.pack("<H", prob_book.size) + prob_book.astype("<f4").tobytes())
            parts.append(_encode(probabilities, prob_book).tobytes())
            if j < order:
                # Code 0 is an exact 0.0: the weight of a context with no stored backoff weight.
                weights = np.array([value for gram, value in zip(entries, backoffs) if gram in model.bow])
                bow_book = np.concatenate(([0.0], kmeans_codebook(weights, 2 ** bits - 1) if weights.size else [])).astype(np.float32)
                codes = np.where([gram in model.bow for gram in entries], _encode(backoffs, bow_book[1:]).astype(np.int64) + 1, 0)
                parts.append(struct.pack("<H", bow_book.size) + bow_book.astype("<f4").tobytes())
                parts.append(codes.astype(np.uint8).tobytes())
        if j < order:
            children = grams[j + 1]
            position = {gram: index for index, gram in enumerate(entries)}
            first = np.zeros(len(entries) + 1, dtype=np.int64)
            parents = np.array([position[gram[:-1]] for gram in children], dtype=np.int64)
            if parents.size and np.any(np.diff(parents) < 0):
                raise AssertionError(f"order {j + 1} entries are not grouped by parent")
            np.add.at(first, parents + 1, 1)
            first = np.cumsum(first)
            width = 2 if len(children) < 2 ** 16 else 3 if len(children) < 2 ** 24 else 4
            packed = np.frombuffer(first.astype("<u4").tobytes(), dtype=np.uint8).reshape(-1, 4)[:, :width]
            parts.append(struct.pack("<B", width) + packed.tobytes())
    return b"".join(parts)


def deserialise(blob: bytes) -> BackoffModel:
    if blob[:4] != b"CNG1":
        raise ValueError("not a CNG1 model")
    offset = 4
    order, bits = struct.unpack_from("<BB", blob, offset)
    offset += 2
    counts = struct.unpack_from(f"<{order}I", blob, offset)
    offset += 4 * order
    prob, bow = {}, {}
    parent_grams = None
    parent_first = None
    for j in range(1, order + 1):
        count = counts[j - 1]
        symbols = np.frombuffer(blob, dtype=np.uint8, count=count, offset=offset)
        offset += count
        if bits == 0:
            probabilities = np.frombuffer(blob, dtype="<f4", count=count, offset=offset).astype(np.float64)
            offset += 4 * count
            if j < order:
                backoffs = np.frombuffer(blob, dtype="<f4", count=count, offset=offset).astype(np.float64)
                offset += 4 * count
                has_bow = np.ones(count, dtype=bool)
        else:
            size = struct.unpack_from("<H", blob, offset)[0]
            book = np.frombuffer(blob, dtype="<f4", count=size, offset=offset + 2).astype(np.float64)
            offset += 2 + 4 * size
            probabilities = book[np.frombuffer(blob, dtype=np.uint8, count=count, offset=offset)]
            offset += count
            if j < order:
                size = struct.unpack_from("<H", blob, offset)[0]
                book = np.frombuffer(blob, dtype="<f4", count=size, offset=offset + 2).astype(np.float64)
                offset += 2 + 4 * size
                codes = np.frombuffer(blob, dtype=np.uint8, count=count, offset=offset)
                offset += count
                backoffs = book[codes]
                has_bow = codes > 0
        if j == 1:
            grams = [SYMBOLS[symbol] for symbol in symbols]
        else:
            grams = [None] * count
            for parent_index, parent in enumerate(parent_grams):
                for child in range(parent_first[parent_index], parent_first[parent_index + 1]):
                    grams[child] = parent + SYMBOLS[symbols[child]]
        for index, gram in enumerate(grams):
            if gram != BOS:
                prob[gram] = float(probabilities[index])
            if j < order and has_bow[index]:
                bow[gram] = float(backoffs[index])
        if j < order:
            width = blob[offset]
            offset += 1
            raw_first = np.frombuffer(blob, dtype=np.uint8, count=(count + 1) * width, offset=offset).reshape(-1, width)
            offset += (count + 1) * width
            padded = np.zeros((count + 1, 4), dtype=np.uint8)
            padded[:, :width] = raw_first
            parent_first = np.frombuffer(padded.tobytes(), dtype="<u4").astype(np.int64)
            parent_grams = grams
    if offset != len(blob):
        raise ValueError(f"{len(blob) - offset} bytes left over after decoding")
    return BackoffModel(order, prob, bow)


def quantised_copy(model: BackoffModel, bits: int | None) -> tuple[BackoffModel, bytes]:
    blob = serialise(model, bits)
    return deserialise(blob), blob


# ---- The detector ----

class CharNgram(Detector):
    """Settings are class attributes; a subclass per variant sets its name and settings. Keyword
    arguments override them, which the tuning script uses."""
    name = "char_ngram"
    order = 5
    smoothing = "kn"
    use_dev = True                 # train each model on the dev streams of its language
    english_from_dev = True        # False keeps dev English out of training
    external_english_sentences = 0
    external_pinyin_streams = 0
    external_alpha = 1.0
    external_seed = 20261205
    augment_slips = 0              # slipped copies per clean dev stream (keyboard_noise operators)
    augment_first_segment_only = False  # a copy holds only the slipped first segment and its space
    prune_threshold = 0.0          # Stolcke threshold; 0 keeps every n-gram
    bits = 8                       # 8-bit codes, or None for float32 values
    prior = 0.0                    # added to the log-likelihood ratio (natural log)
    temperature = 8.0              # p = sigmoid((ratio + prior) / temperature)

    def __init__(self, **settings):
        for key, value in settings.items():
            if not hasattr(type(self), key):
                raise AttributeError(f"unknown setting {key!r}")
            setattr(self, key, value)
        self._last = None

    def training_texts(self, dev_cases: list[dict]) -> tuple[list[str], list[str]]:
        english, pinyin = [], []
        if self.use_dev:
            for case in dev_cases:
                if case["language"] == "zh":
                    pinyin.append(case["stream"])
                elif self.english_from_dev:
                    english.append(case["stream"])
            if self.augment_slips:
                english_extra, pinyin_extra = slipped_copies(dev_cases, self.augment_slips, self.external_seed, self.augment_first_segment_only)
                if self.english_from_dev:
                    english += english_extra
                pinyin += pinyin_extra
        return english, pinyin

    def external_texts(self) -> tuple[list[str], list[str]]:
        english = external_english(self.external_english_sentences, self.external_alpha, self.external_seed) \
            if self.external_english_sentences else []
        pinyin = external_pinyin(self.external_pinyin_streams, self.external_alpha, self.external_seed + 1) \
            if self.external_pinyin_streams else []
        return english, pinyin

    def fit(self, dev_cases: list[dict]) -> None:
        dev_english, dev_pinyin = self.training_texts(dev_cases)
        external_english_texts, external_pinyin_texts = self.external_texts()
        self.training_sizes = {"dev_english": len(dev_english), "dev_pinyin": len(dev_pinyin),
                               "external_english": len(external_english_texts), "external_pinyin": len(external_pinyin_texts)}
        models, blobs = [], []
        for dev_texts, external in ((dev_english, external_english_texts), (dev_pinyin, external_pinyin_texts)):
            bundles = []
            if dev_texts:
                bundles.append(count_raw([BOS + text for text in dev_texts], self.order))
            if external:
                bundles.append(_cached_raw(external, self.order))
            if not bundles:
                raise ValueError(f"{self.name}: a model has no training text")
            raw = bundles[0] if len(bundles) == 1 else merge_raw(bundles, self.order)
            model = train(raw, self.order, self.smoothing)
            prune(model, raw, self.prune_threshold)
            decoded, blob = quantised_copy(model, self.bits)
            models.append(decoded)
            blobs.append(blob)
        self.english, self.pinyin = models
        self.blobs = blobs
        self.ngram_counts = {"english": self.english.counts(), "pinyin": self.pinyin.counts()}
        self._last = None

    def log_ratio(self, prefix: str) -> float:
        last = self._last
        if last is not None and len(prefix) == len(last[0]) + 1 and prefix.startswith(last[0]):
            history = BOS + last[0]
            symbol = prefix[-1]
            english = last[1] + self.english.logp(history, symbol)
            pinyin = last[2] + self.pinyin.logp(history, symbol)
        else:
            english = pinyin = 0.0
            history = BOS
            for symbol in prefix:
                english += self.english.logp(history, symbol)
                pinyin += self.pinyin.logp(history, symbol)
                history += symbol
        self._last = (prefix, english, pinyin)
        return pinyin - english

    def p_chinese(self, prefix: str) -> float:
        x = (self.log_ratio(prefix) + self.prior) / self.temperature
        if x >= 0:
            return 1.0 / (1.0 + math.exp(-x))
        e = math.exp(x)
        return e / (1.0 + e)

    def size_bytes(self) -> int:
        # The two model files plus the prior and the temperature as two float32 values.
        return sum(len(blob) for blob in self.blobs) + 8


_RAW_CACHE: dict = {}


def _cached_raw(texts: list[str], order: int) -> list[dict]:
    key = (id(texts), len(texts), order)
    if key not in _RAW_CACHE:
        _RAW_CACHE[key] = count_raw([BOS + text for text in texts], order)
    return _RAW_CACHE[key]


# ---- Variants ----
# Settings come from the cross-validated tuning on dev (char_ngram_work/tune.py). Each prior is
# minus the out-of-fold log-ratio at the first-space 1% threshold, so p >= 0.5 sits near that target.

class CharNgramDevN3(CharNgram):
    """Dev streams only, order 3, no pruning."""
    name = "char_ngram_dev_n3"
    order = 3
    prior = -2.61


class CharNgramExtN5(CharNgram):
    """External text only (400,000 wordfreq pseudo-sentences, 400,000 dictionary pseudo-clauses),
    order 5, pruned. No dev stream is used, so its dev scores are scores of unseen text."""
    name = "char_ngram_ext_n5"
    order = 5
    use_dev = False
    external_english_sentences = 400000
    external_pinyin_streams = 400000
    prune_threshold = 1e-6
    prior = -3.73


class CharNgramN4(CharNgram):
    """Dev streams plus 50,000 dictionary pseudo-clauses for the Pinyin model, order 4, pruned."""
    name = "char_ngram_n4"
    order = 4
    external_pinyin_streams = 50000
    prune_threshold = 1e-6
    prior = -1.41


class CharNgramN4Aug(CharNgramN4):
    """CharNgramN4 plus two slipped copies of each clean dev stream."""
    name = "char_ngram_n4_aug"
    augment_slips = 2
    prior = 0.07


class CharNgramN5Aug(CharNgramN4Aug):
    """CharNgramN4Aug at order 5."""
    name = "char_ngram_n5_aug"
    order = 5
    prior = 0.38


class CharNgramN4AugInSample(CharNgramN4Aug):
    """The same model as CharNgramN4Aug, run with run_detector.py, so its dev scores are in-sample."""
    name = "char_ngram_n4_aug_insample"
