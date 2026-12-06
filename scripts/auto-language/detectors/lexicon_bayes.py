"""Detector family "lexicon_bayes": a generative lexicon model of each language, combined by Bayes' rule.

For a typed prefix, the detector computes two likelihoods and returns the posterior that the
person types Pinyin:

    P(Chinese | prefix) = prior_zh * P(prefix | Chinese) / (prior_zh * P(prefix | Chinese) + prior_en * P(prefix | English))

The scorer only uses the order of the numbers, so the detector returns sigmoid(log odds / TEMPERATURE).
Dividing by TEMPERATURE keeps confident scores apart and does not move the p = 0.5 point.

English model, P(prefix | English):
- A stream is a sequence of words with one space after each word.
- A word comes from the unigram frequencies of wordfreq ("best" English list), at or above a Zipf
  cutoff. The words below the cutoff give the out-of-vocabulary weight. A letter trigram model,
  trained on those rare word types, spells an out-of-vocabulary word.
- The word being typed gets its prefix probability: the sum of the word probabilities in its
  subtree of a letter trie.

Chinese model, P(prefix | Chinese):
- Words are the Pinyin strings of Shared/pinyin-dictionary.txt, with the frequencies of all
  characters that share one Pinyin string added together. A share SYLLABLE_FLOOR of the probability
  goes to every syllable of data/pinyin_syllables.txt, so any syllable sequence has a probability.
- The model mixes three typing styles: whole clauses, word by word, and the first letter of each
  syllable (initials). The style weights are the dev shares of the matching categories.
- A segment (the letters between two spaces) is a sequence of words. After each word the typist
  presses space with a chance that the space model gives, else types the next word.
- Space model, learned on dev for each style from the most probable split of each clean segment
  into dictionary words. SPACE_MODEL "geometric": one chance q = segments / words. SPACE_MODEL
  "by_length": the chance depends on the letters typed so far in the segment, pulled toward q.
- The prefix probability of a segment comes from a forward pass (dynamic programming) over the
  letter trie. The pass keeps a probability for each trie node the typed letters can reach.

Slips: both models type each letter through a slip channel: a neighbor key, a dropped letter, an
extra letter, a doubled letter, or two swapped letters. The neighbor keys come from
scripts/typing-evaluation/keyboard_noise.py. SLIP_RATE (Chinese) and ENGLISH_SLIP_RATE are the
chances of a slip per letter. The value "dev" counts the labeled slips per letter on dev.

Word probabilities are rounded to steps of 1/8 of a natural-log unit, so one byte stores each.
size_bytes() counts the word lists at one byte of frequency per word, plus the letter trigram table.

Variants (run_detector.py takes module:Class):
- LexiconBayesBest, "lexicon_bayes": the variant chosen on dev. Space model by length, syllable
  floor 0.1, slip rates from dev.
- LexiconBayes, "lexicon_bayes_geometric": the first version. Geometric space model, slip rate 0.01.
- LexiconBayesLight and LexiconBayesHeavy: two smoothing settings with the space model by length.
- LexiconBayesPriorLow: the chosen variant with a Pinyin prior of 0.1 in place of 0.5.
- LexiconBayesUniformStyle: the chosen variant with equal style weights.
detectors/lexicon_bayes_tune.py holds the dev grid, and detectors/lexicon_bayes_tuning.tsv its log.
"""
import collections
import importlib
import math
import re
import sys

import benchmark
from detectors.base import Detector

WORKTREE = benchmark.HERE.parents[1]
PINYIN_DICTIONARY = WORKTREE / "Shared" / "pinyin-dictionary.txt"
TYPING_EVALUATION = WORKTREE / "scripts" / "typing-evaluation"
ENGLISH_TOKEN = re.compile(r"[a-z]+('[a-z]+)?")
LOG_STEP = 1.0 / 8.0
END = "$"
START = "^"


def keyboard_neighbors() -> dict[str, list[str]]:
    """The neighbor keys of each letter, from the slip generators that built the benchmark."""
    writes_bytecode = sys.dont_write_bytecode
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(TYPING_EVALUATION))
    try:
        module = importlib.import_module("keyboard_noise")
    finally:
        sys.path.remove(str(TYPING_EVALUATION))
        sys.dont_write_bytecode = writes_bytecode
    return {letter: list(neighbors) for letter, neighbors in module.NEIGHBORS.items()}


def quantized(probabilities: dict[str, float]) -> dict[str, float]:
    """Rounds each log probability to LOG_STEP, then makes the probabilities sum to 1."""
    rounded = {word: math.exp(round(math.log(p) / LOG_STEP) * LOG_STEP) for word, p in probabilities.items() if p > 0.0}
    total = sum(rounded.values())
    return {word: p / total for word, p in rounded.items()}


def logsumexp(values) -> float:
    values = [value for value in values if value != -math.inf]
    if not values:
        return -math.inf
    top = max(values)
    return top + math.log(sum(math.exp(value - top) for value in values))


class LetterTrie:
    """Words in a letter trie. mass[node] is the probability of all words below the node, and
    word[node] the probability of the word that ends at the node. boundary[node] marks a syllable
    end inside a Pinyin word, where a typist may put an apostrophe."""

    def __init__(self):
        self.children: list[dict[str, int]] = [{}]
        self.mass: list[float] = [0.0]
        self.word: list[float] = [0.0]
        self.boundary: list[bool] = [False]

    def add(self, letters: str, probability: float, boundaries: frozenset = frozenset()) -> None:
        node = 0
        self.mass[0] += probability
        for index, letter in enumerate(letters):
            child = self.children[node].get(letter)
            if child is None:
                child = len(self.children)
                self.children.append({})
                self.mass.append(0.0)
                self.word.append(0.0)
                self.boundary.append(False)
                self.children[node][letter] = child
            node = child
            self.mass[node] += probability
            if index + 1 in boundaries:
                self.boundary[node] = True
        self.word[node] += probability

    def nodes(self) -> int:
        return len(self.children)


class SlipChannel:
    """The chance of each slip kind per letter. SLIP_SHARES splits the slip rate among the kinds."""

    SLIP_SHARES = {"substitute": 0.40, "delete": 0.20, "insert": 0.15, "double": 0.10, "transpose": 0.15}

    def __init__(self, rate: float, neighbors: dict[str, list[str]]):
        shares = self.SLIP_SHARES
        self.rate = rate
        self.keep = 1.0 - rate
        self.delete = rate * shares["delete"]
        # An extra letter is most often a neighbor of a letter next to it; spread it over 10 letters.
        self.insert = rate * shares["insert"] / 10.0
        self.double = rate * shares["double"]
        self.transpose = rate * shares["transpose"]
        substitute = rate * shares["substitute"]
        # Typed letter c for meant letter d, with c a neighbor of d: substitute / (neighbors of d).
        # The neighbor relation is symmetric, so the meant letters for a typed c are c's neighbors.
        self.substitutes = {
            typed: [(meant, substitute / len(neighbors[meant])) for meant in neighbors[typed]]
            for typed in neighbors
        }


class TrieChannel:
    """Forward pass of typed letters over a letter trie, through a slip channel.

    A state is (nodes, log_scale): nodes maps a trie node to a weight g, and the probability of
    the typed letters with the meant word below that node is g * mass[node] * exp(log_scale).
    With space_by_length set, a word may end and the next word start inside one segment
    (Chinese): space_by_length[L] is the chance of a space after a word that ends when L letters
    of the segment are typed (the last entry serves every longer segment). Without it, a segment
    is one word (English).
    """

    def __init__(self, trie: LetterTrie, slips: SlipChannel | None, space_by_length: list[float] | None,
                 apostrophe_at_boundaries: float | None, beam: float):
        self.trie = trie
        self.slips = slips
        self.space = space_by_length
        self.apostrophe = apostrophe_at_boundaries
        self.beam = beam

    def space_probability(self, length: int) -> float:
        if self.space is None:
            return 1.0
        return self.space[min(length, len(self.space) - 1)]

    def initial(self):
        return ({0: 1.0}, 0.0)

    def advance(self, state1, state2, letter: str, previous_letter: str | None, length: int):
        """The state after one more typed letter, the length-th of the segment. state1 is the
        state before this letter and state2 the state before the previous letter (for two
        swapped letters)."""
        nodes1, log1 = state1
        children = self.trie.children
        word = self.trie.word
        mass = self.trie.mass
        slips = self.slips
        loop = None if self.space is None else 1.0 - self.space_probability(length)
        loop_before = None if self.space is None else 1.0 - self.space_probability(length - 1)
        out: dict[int, float] = {}
        get = out.get
        # After an apostrophe the word-end states have already reached the root; no second pass.
        close_words = loop is not None and not (letter == "'" and self.apostrophe is not None)

        if letter == "'" and self.apostrophe is not None:
            # Pinyin: an apostrophe may separate syllables, between words or at a syllable end.
            boundary = self.trie.boundary
            insert = slips.insert if slips is not None else 0.0
            for node, g in nodes1.items():
                weight = insert
                if node == 0 or boundary[node]:
                    weight += self.apostrophe
                if weight:
                    out[node] = get(node, 0.0) + g * weight
        elif slips is None:
            for node, g in nodes1.items():
                child = children[node].get(letter)
                if child is not None:
                    out[child] = get(child, 0.0) + g
        else:
            keep = slips.keep
            substitutes = slips.substitutes.get(letter, ())
            extra = slips.double if letter == previous_letter else slips.insert
            delete = slips.delete
            root_child = children[0].get(letter)
            for node, g in nodes1.items():
                branch = children[node]
                child = branch.get(letter)
                if child is not None:
                    out[child] = get(child, 0.0) + g * keep
                for meant, weight in substitutes:
                    child = branch.get(meant)
                    if child is not None:
                        out[child] = get(child, 0.0) + g * weight
                out[node] = get(node, 0.0) + g * extra
                dropped = g * delete * keep
                for skipped in branch.values():
                    child = children[skipped].get(letter)
                    if child is not None:
                        out[child] = get(child, 0.0) + dropped
                    if loop_before is not None and root_child is not None and word[skipped]:
                        # The last letter of a word was dropped and this letter starts the next word.
                        out[root_child] = get(root_child, 0.0) + dropped * word[skipped] * loop_before
            if state2 is not None and previous_letter is not None and previous_letter != letter and previous_letter != "'":
                nodes2, log2 = state2
                factor = math.exp(log2 - log1) * slips.transpose
                for node, g in nodes2.items():
                    first = children[node].get(letter)
                    if first is not None:
                        second = children[first].get(previous_letter)
                        if second is not None:
                            out[second] = get(second, 0.0) + g * factor

        if close_words and out:
            ended = 0.0
            for node, g in out.items():
                probability = word[node]
                if probability:
                    ended += g * probability
            if ended:
                out[0] = get(0, 0.0) + ended * loop

        if not out:
            return ({}, -math.inf)
        best = max(g * mass[node] for node, g in out.items())
        if best <= 0.0:
            return ({}, -math.inf)
        cut = best * self.beam
        kept = {node: g / best for node, g in out.items() if g * mass[node] >= cut}
        return (kept, log1 + math.log(best))

    def partial_log(self, state) -> float:
        nodes, log_scale = state
        if not nodes:
            return -math.inf
        mass = self.trie.mass
        return log_scale + math.log(sum(g * mass[node] for node, g in nodes.items()))

    def complete_log(self, state, length: int) -> float:
        """The segment of length letters ends here: a word ends, then the space."""
        nodes, log_scale = state
        if not nodes:
            return -math.inf
        word = self.trie.word
        children = self.trie.children
        delete = self.slips.delete if self.slips is not None else 0.0
        total = 0.0
        for node, g in nodes.items():
            total += g * word[node]
            if delete:
                # The last letter of the word was dropped.
                for skipped in children[node].values():
                    total += g * delete * word[skipped]
        total *= self.space_probability(length)
        return log_scale + math.log(total) if total > 0.0 else -math.inf


class LetterTrigram:
    """Spells an out-of-vocabulary English word letter by letter. Each order backs off to the one
    below it with a Dirichlet weight BETA (interpolated smoothing)."""

    def __init__(self, words, beta: float):
        self.beta = beta
        trigram = collections.Counter()
        bigram = collections.Counter()
        unigram = collections.Counter()
        for word in words:
            symbols = START + START + word + END
            for index in range(2, len(symbols)):
                trigram[symbols[index - 2:index + 1]] += 1
                bigram[symbols[index - 1:index + 1]] += 1
                unigram[symbols[index]] += 1
        letters = list("abcdefghijklmnopqrstuvwxyz'")
        outputs = letters + [END]
        histories = letters + [START]
        total = sum(unigram.values())
        self.p1 = {symbol: (unigram[symbol] + 1.0) / (total + len(outputs)) for symbol in outputs}
        history1 = collections.Counter()
        for pair, count in bigram.items():
            history1[pair[0]] += count
        history2 = collections.Counter()
        for triple, count in trigram.items():
            history2[triple[:2]] += count
        self.p2 = {}
        for first in histories:
            for symbol in outputs:
                self.p2[first + symbol] = (bigram[first + symbol] + beta * self.p1[symbol]) / (history1[first] + beta)
        self.log3 = {}
        for first in histories:
            for second in histories:
                if second == START and first != START:
                    continue
                history = first + second
                for symbol in outputs:
                    p = (trigram[history + symbol] + beta * self.p2[second + symbol]) / (history2[history] + beta)
                    self.log3[history + symbol] = round(math.log(p) / LOG_STEP) * LOG_STEP
        self.memo: dict[str, float] = {"": 0.0}

    def table_bytes(self) -> int:
        return len(self.log3)

    def partial_log(self, letters: str) -> float:
        known = self.memo.get(letters)
        if known is not None:
            return known
        head = self.partial_log(letters[:-1])
        padded = (START + START + letters)[-3:]
        value = head + self.log3.get(padded, -math.inf)
        self.memo[letters] = value
        return value

    def complete_log(self, letters: str) -> float:
        padded = (START + START + letters + END)[-3:]
        return self.partial_log(letters) + self.log3.get(padded, -math.inf)


class LexiconBayes(Detector):
    """The first version: one space chance per style after every word (geometric space model)."""
    name = "lexicon_bayes_geometric"

    # English vocabulary: wordfreq words at or above this Zipf value. Rarer words make up the
    # out-of-vocabulary weight, which the letter trigram spells.
    ENGLISH_ZIPF_CUTOFF = 2.0
    # The smallest out-of-vocabulary weight, used when the words below the cutoff hold less.
    OOV_WEIGHT_FLOOR = 0.01
    TRIGRAM_BETA = 2.0
    # Share of the Chinese word probability that goes to the syllables, evenly.
    SYLLABLE_FLOOR = 0.02
    # Chance of a slip per typed letter, in both languages. "dev" means the labeled slips of the
    # dev Chinese streams divided by their letters (see _dev_slip_rates).
    SLIP_RATE = 0.01
    # Chance of a slip per letter in the English model only. None means SLIP_RATE. "dev" means
    # the labeled slips of the dev English streams divided by the letters of their first words.
    ENGLISH_SLIP_RATE = None
    # "geometric": one space chance q per style after every word. "by_length": the space chance
    # after a word depends on the letters typed in the segment, pulled toward q with weight
    # SPACE_SMOOTHING (in word ends).
    SPACE_MODEL = "geometric"
    SPACE_SMOOTHING = 5.0
    SPACE_MAX_LENGTH = 40
    # Chance that a Pinyin typist puts an apostrophe at a syllable end.
    APOSTROPHE_RATE = 0.002
    # Prior probability that a stream is Pinyin. None means the share of Chinese streams on dev.
    PRIOR_CHINESE = 0.5
    # Typing style weights. None means the share of each style's categories on dev.
    STYLE_WEIGHTS = None
    TEMPERATURE = 8.0
    BEAM = 1e-4
    STATE_CACHE = 256
    STYLES = ("clause", "word", "initials")
    STYLE_CATEGORIES = {"clause": ("zh_clause", "zh_clause_slip"), "word": ("zh_word_commit",), "initials": ("zh_initials",)}
    # The clean categories whose segments teach the space model of each style.
    SPACE_MODEL_CATEGORIES = {"clause": "zh_clause", "word": "zh_word_commit", "initials": "zh_initials"}

    # ---- Fitting ----

    def fit(self, dev_cases: list[dict]) -> None:
        neighbors = keyboard_neighbors()
        dev_chinese_rate, dev_english_rate = self._dev_slip_rates(dev_cases)
        chinese_rate = dev_chinese_rate if self.SLIP_RATE == "dev" else self.SLIP_RATE
        if self.ENGLISH_SLIP_RATE is None:
            english_rate = chinese_rate
        elif self.ENGLISH_SLIP_RATE == "dev":
            english_rate = dev_english_rate
        else:
            english_rate = self.ENGLISH_SLIP_RATE
        self.slip_rates = {"chinese": chinese_rate, "english": english_rate}
        self.slips = SlipChannel(chinese_rate, neighbors) if chinese_rate > 0.0 else None
        self.english_slips = SlipChannel(english_rate, neighbors) if english_rate > 0.0 else None
        self._build_english()
        self._build_chinese()
        self._fit_space_model(dev_cases)
        self._fit_priors(dev_cases)
        self._build_channels()
        self._complete: dict[str, tuple] = {}
        self._partial: dict[str, tuple] = {"": (0.0,) * (1 + len(self.STYLES))}
        self._states = [collections.OrderedDict() for _ in self.channels]

    @staticmethod
    def _dev_slip_rates(dev_cases: list[dict]) -> tuple[float, float]:
        """Slips per letter on dev. A zh_clause_slip stream holds one slip, two for "two_errors";
        Chinese letters are all letters of the Chinese streams. An en_tatoeba_slip stream holds
        one slip in its first word; English letters are the letters of the English first words."""
        chinese_slips = chinese_letters = english_slips = english_letters = 0
        for case in dev_cases:
            if case["language"] == "zh":
                chinese_letters += len(case["stream"].replace(" ", ""))
                if case["category"] == "zh_clause_slip":
                    chinese_slips += 2 if case["detail"] == "two_errors" else 1
            else:
                english_letters += len(case["first_segment"])
                if case["category"] == "en_tatoeba_slip":
                    english_slips += 1
        if chinese_slips == 0 or english_slips == 0:
            raise RuntimeError("the dev cases hold no labeled slips to estimate a slip rate from")
        return chinese_slips / chinese_letters, english_slips / english_letters

    def _build_english(self) -> None:
        import wordfreq

        frequencies = wordfreq.get_frequency_dict("en", wordlist="best")
        tokens = {word: f for word, f in frequencies.items() if ENGLISH_TOKEN.fullmatch(word)}
        cutoff = 10.0 ** (self.ENGLISH_ZIPF_CUTOFF - 9.0)
        vocabulary = {word: f for word, f in tokens.items() if f >= cutoff}
        rare = [word for word, f in tokens.items() if f < cutoff]
        rare_mass = sum(f for word, f in tokens.items() if f < cutoff) / sum(tokens.values())
        self.oov_weight = max(rare_mass, self.OOV_WEIGHT_FLOOR)
        self.english_words = quantized(vocabulary)
        self.english_trie = LetterTrie()
        for word, p in self.english_words.items():
            self.english_trie.add(word, p)
        # The speller learns from the rare word types, which look like out-of-vocabulary words.
        if len(rare) < 10000:
            raise RuntimeError(f"only {len(rare)} wordfreq types fall below Zipf {self.ENGLISH_ZIPF_CUTOFF}; too few to train the speller")
        self.trigram = LetterTrigram(rare, self.TRIGRAM_BETA)
        self.log_in_vocabulary = math.log(1.0 - self.oov_weight)
        self.log_oov = math.log(self.oov_weight)

    def _build_chinese(self) -> None:
        syllables = sorted(benchmark.pinyin_syllables())
        self.pinyin_syllable_count = len(syllables)
        by_letters = collections.Counter()
        syllables_of = {}
        with PINYIN_DICTIONARY.open(encoding="utf-8") as rows:
            for row in rows:
                pinyin, _hanzi, frequency = row.rstrip("\n").split("\t")
                parts = pinyin.split()
                letters = "".join(parts)
                by_letters[letters] += float(frequency)
                syllables_of.setdefault(letters, parts)
        total = sum(by_letters.values())
        words = {letters: (1.0 - self.SYLLABLE_FLOOR) * f / total for letters, f in by_letters.items()}
        for syllable in syllables:
            words[syllable] = words.get(syllable, 0.0) + self.SYLLABLE_FLOOR / len(syllables)
            syllables_of.setdefault(syllable, [syllable])
        self.chinese_words = quantized(words)
        self.chinese_trie = LetterTrie()
        initials = collections.Counter()
        for letters, p in self.chinese_words.items():
            parts = syllables_of[letters]
            ends = set()
            position = 0
            for part in parts[:-1]:
                position += len(part)
                ends.add(position)
            self.chinese_trie.add(letters, p, frozenset(ends))
            # The benchmark's initials are the first letter of each syllable ("zh" gives "z").
            initials["".join(part[0] for part in parts)] += p
        self.initials_words = quantized(dict(initials))
        self.initials_trie = LetterTrie()
        for letters, p in self.initials_words.items():
            self.initials_trie.add(letters, p)
        self.chinese_log = {letters: math.log(p) for letters, p in self.chinese_words.items()}
        self.initials_log = {letters: math.log(p) for letters, p in self.initials_words.items()}

    @staticmethod
    def _viterbi_word_ends(segment: str, log_words: dict[str, float], longest: int) -> list[int] | None:
        """The letter positions where words end in the most probable split of the segment into
        words, or None when no split exists."""
        best = [(-math.inf, -1)] * (len(segment) + 1)
        best[0] = (0.0, -1)
        for end in range(1, len(segment) + 1):
            for start in range(max(0, end - longest), end):
                score = best[start][0]
                if score == -math.inf:
                    continue
                log_p = log_words.get(segment[start:end])
                if log_p is not None and score + log_p > best[end][0]:
                    best[end] = (score + log_p, start)
        if best[-1][0] == -math.inf:
            return None
        ends = []
        position = len(segment)
        while position > 0:
            ends.append(position)
            position = best[position][1]
        return ends[::-1]

    def _fit_space_model(self, dev_cases: list[dict]) -> None:
        """The space model of each style, from the clean dev segments of that style. Each segment
        is split into dictionary words by the most probable split. q is segments divided by
        words. With SPACE_MODEL "by_length", the space chance after a word that ends at letter L
        is (spaces at L + SPACE_SMOOTHING * q) / (word ends at L + SPACE_SMOOTHING)."""
        if self.SPACE_MODEL not in ("geometric", "by_length"):
            raise ValueError(f"unknown SPACE_MODEL {self.SPACE_MODEL!r}")
        self.space_probability = {}
        self.space_by_length = {}
        self.space_counts = {}
        longest_chinese = max(len(word) for word in self.chinese_log)
        longest_initials = max(len(word) for word in self.initials_log)
        for style, category in self.SPACE_MODEL_CATEGORIES.items():
            log_words, longest = (self.initials_log, longest_initials) if style == "initials" else (self.chinese_log, longest_chinese)
            segments = words = unsplit = 0
            ends_at = [0] * (self.SPACE_MAX_LENGTH + 1)
            spaces_at = [0] * (self.SPACE_MAX_LENGTH + 1)
            for case in dev_cases:
                if case["category"] != category:
                    continue
                pieces = case["stream"].split(" ")
                # The last piece is empty after a final space, or a word the 40-letter cut left open.
                for piece in pieces[:-1]:
                    ends = self._viterbi_word_ends(piece, log_words, longest)
                    if ends is None:
                        unsplit += 1
                        continue
                    segments += 1
                    words += len(ends)
                    for end in ends:
                        ends_at[min(end, self.SPACE_MAX_LENGTH)] += 1
                    spaces_at[min(ends[-1], self.SPACE_MAX_LENGTH)] += 1
            if segments == 0:
                raise RuntimeError(f"no dev segments of {category} to fit the space model of style {style}")
            q = segments / words
            self.space_probability[style] = q
            if self.SPACE_MODEL == "geometric":
                self.space_by_length[style] = [q]
            else:
                m = self.SPACE_SMOOTHING
                self.space_by_length[style] = [(spaces_at[length] + m * q) / (ends_at[length] + m) for length in range(self.SPACE_MAX_LENGTH + 1)]
            self.space_counts[style] = {"segments": segments, "words": words, "unsplit": unsplit}

    def _fit_priors(self, dev_cases: list[dict]) -> None:
        chinese = [case for case in dev_cases if case["language"] == "zh"]
        if self.PRIOR_CHINESE is None:
            prior = len(chinese) / len(dev_cases)
        else:
            prior = self.PRIOR_CHINESE
        self.log_prior_ratio = math.log(prior) - math.log(1.0 - prior)
        self.prior_chinese = prior
        if self.STYLE_WEIGHTS is None:
            counts = collections.Counter(case["category"] for case in chinese)
            weights = {style: sum(counts[c] for c in categories) / len(chinese) for style, categories in self.STYLE_CATEGORIES.items()}
        else:
            weights = dict(self.STYLE_WEIGHTS)
        if abs(sum(weights.values()) - 1.0) > 1e-9 or set(weights) != set(self.STYLES):
            raise ValueError(f"style weights {weights} must cover {self.STYLES} and sum to 1")
        self.style_weights = weights
        self.log_style = [math.log(weights[style]) for style in self.STYLES]

    def _build_channels(self) -> None:
        english = TrieChannel(self.english_trie, self.english_slips, None, None, self.BEAM)
        chinese = []
        for style in self.STYLES:
            space = self.space_by_length[style]
            if style == "initials":
                chinese.append(TrieChannel(self.initials_trie, None, space, None, self.BEAM))
            else:
                chinese.append(TrieChannel(self.chinese_trie, self.slips, space, self.APOSTROPHE_RATE, self.BEAM))
        self.channels = [english] + chinese

    # ---- Prediction ----

    def _state(self, index: int, segment: str):
        cache = self._states[index]
        state = cache.get(segment)
        if state is not None:
            cache.move_to_end(segment)
            return state
        channel = self.channels[index]
        if segment == "":
            state = channel.initial()
        else:
            state1 = self._state(index, segment[:-1])
            state2 = self._state(index, segment[:-2]) if len(segment) >= 2 else None
            previous = segment[-2] if len(segment) >= 2 else None
            state = channel.advance(state1, state2, segment[-1], previous, len(segment))
        cache[segment] = state
        if len(cache) > self.STATE_CACHE:
            cache.popitem(last=False)
        return state

    def _english_mix(self, trie_log: float, trigram_log: float) -> float:
        return logsumexp([self.log_in_vocabulary + trie_log, self.log_oov + trigram_log])

    def _segment_partial(self, segment: str) -> tuple:
        known = self._partial.get(segment)
        if known is None:
            english = self._english_mix(self.channels[0].partial_log(self._state(0, segment)), self.trigram.partial_log(segment))
            known = (english,) + tuple(self.channels[i].partial_log(self._state(i, segment)) for i in range(1, len(self.channels)))
            self._partial[segment] = known
        return known

    def _segment_complete(self, segment: str) -> tuple:
        known = self._complete.get(segment)
        if known is None:
            length = len(segment)
            english = self._english_mix(self.channels[0].complete_log(self._state(0, segment), length), self.trigram.complete_log(segment))
            known = (english,) + tuple(self.channels[i].complete_log(self._state(i, segment), length) for i in range(1, len(self.channels)))
            self._complete[segment] = known
        return known

    def component_logs(self, prefix: str) -> list[float]:
        """log P(prefix | English), then log P(prefix | Chinese, style) for each style."""
        pieces = prefix.split(" ")
        totals = list(self._segment_partial(pieces[-1]))
        for piece in pieces[:-1]:
            complete = self._segment_complete(piece)
            for index in range(len(totals)):
                totals[index] += complete[index]
        return totals

    def log_odds(self, prefix: str) -> float:
        logs = self.component_logs(prefix)
        chinese = logsumexp([weight + value for weight, value in zip(self.log_style, logs[1:])])
        english = logs[0]
        if chinese == -math.inf and english == -math.inf:
            raise ValueError(f"both models give probability 0 to {prefix!r}")
        if chinese == -math.inf:
            return -math.inf
        if english == -math.inf:
            return math.inf
        return self.log_prior_ratio + chinese - english

    def p_chinese(self, prefix: str) -> float:
        x = self.log_odds(prefix) / self.TEMPERATURE
        if x >= 0.0:
            return 1.0 / (1.0 + math.exp(-x))
        z = math.exp(x)
        return z / (1.0 + z)

    def size_bytes(self) -> int:
        """Word lists as text with one frequency byte per word, the trigram table at one byte per
        entry, and the syllable list. The initials table is derived from the Pinyin list."""
        english = sum(len(word.encode("utf-8")) + 2 for word in self.english_words)
        chinese = sum(len(word) + 2 for word in self.chinese_words)
        syllables = sum(len(syllable) + 1 for syllable in benchmark.pinyin_syllables())
        return english + chinese + self.trigram.table_bytes() + syllables


class LexiconBayesBest(LexiconBayes):
    """The variant chosen on dev: the space chance depends on the segment length, a syllable floor
    of 0.1, and slip rates estimated on dev (about 0.02 per letter for Chinese and 0.045 for
    English first words)."""
    name = "lexicon_bayes"
    SPACE_MODEL = "by_length"
    SYLLABLE_FLOOR = 0.1
    SLIP_RATE = "dev"
    ENGLISH_SLIP_RATE = "dev"


class LexiconBayesLight(LexiconBayes):
    """Light smoothing with the length-based space model: few slips, a small syllable floor, a
    small out-of-vocabulary weight."""
    name = "lexicon_bayes_light"
    SPACE_MODEL = "by_length"
    SLIP_RATE = 0.003
    SYLLABLE_FLOOR = 0.005
    OOV_WEIGHT_FLOOR = 0.005


class LexiconBayesHeavy(LexiconBayes):
    """Heavy smoothing with the length-based space model: many slips, a large syllable floor, a
    large out-of-vocabulary weight."""
    name = "lexicon_bayes_heavy"
    SPACE_MODEL = "by_length"
    SLIP_RATE = 0.03
    SYLLABLE_FLOOR = 0.1
    OOV_WEIGHT_FLOOR = 0.05


class LexiconBayesPriorLow(LexiconBayesBest):
    """The chosen variant with a prior of 0.1 for Pinyin. Only the p = 0.5 point can move."""
    name = "lexicon_bayes_prior_low"
    PRIOR_CHINESE = 0.1


class LexiconBayesUniformStyle(LexiconBayesBest):
    """The chosen variant with equal weights for the three typing styles."""
    name = "lexicon_bayes_uniform_style"
    STYLE_WEIGHTS = {"clause": 1.0 / 3.0, "word": 1.0 / 3.0, "initials": 1.0 - 2.0 / 3.0}
