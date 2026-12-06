"""Rule detectors built on toneless Pinyin syllables (the "rules" family).

Every variant gives each segment a score in points, where more points mean more likely Pinyin.
A segment is a run of characters without a space. A segment is "closed" when a space follows it,
and "open" while the person is still typing it. p_chinese turns the points into p with a
sigmoid: p = 1 / (1 + exp(-points / SCALE)). SCALE keeps confident scores apart, so the
scorer can still set a threshold between them.

The variants add one rule at a time:
  a  parse: the segment splits into whole syllables. An open segment may end in a syllable
     prefix; a closed segment must end in a whole syllable. Points rise with the length.
  b  a, and a segment that is an English word loses points. The word list is the first N words
     of data/english_words.txt (wordfreq order, most frequent first). The rarer the word, the
     fewer points it loses. An open segment that starts an English word loses fewer points.
  c  b, and a segment of syllable initials (such as "dh" or "wsm") gains points. An initial is
     one of b p m f d t n l g k h j q x r z c s y w zh ch sh, or a, o, e for the syllables that
     have no consonant initial. Each vowel letter in the string costs points. The rarest English
     letter pair in the string grades the points: "zx" or "qz" almost never occurs in an English
     word, and "th" often does.
  d  c, and space awareness: a short closed segment loses points while the sentence has typed no
     long Pinyin segment. After the first space, every earlier segment adds part of its points.
  e  d, and keyboard slips: a segment that parses after one or two slips gains points, and a
     segment that is one slip away from a common English word loses points. The slip kinds
     match scripts/typing-evaluation/keyboard_noise.py on the phone layout.
  f  e, and the English words of the shipped English lexicon (Shared/lexicon-english.bin,
     108,086 words with Zipf frequencies) join the word list of rule b and the slip guard.
  g  f, and a segment that is a common Chinese word gains points: the spellings of
     Shared/pinyin-dictionary.txt, graded by frequency ("ta", "wo", "ni", "women").

All settings live in DEFAULTS. rules_tune.py changes them on the dev half only. fit() reads no
label: the rules use only the word lists, the syllable list and the phone layout.
"""
import math
from functools import lru_cache

import benchmark
from detectors.base import Detector

# ---- Phone layout, as in scripts/typing-evaluation/keyboard_noise.py ----

ROWS = [("qwertyuiop", 0.0), ("asdfghjkl", 0.5), ("zxcvbnm", 1.5)]
KEY_POSITION = {letter: (offset + index, float(row)) for row, (letters, offset) in enumerate(ROWS) for index, letter in enumerate(letters)}
LETTERS = "".join(letters for letters, _ in ROWS)
NEIGHBOR_DISTANCE = 1.15
NEIGHBORS = {
    letter: "".join(sorted(other for other in LETTERS if other != letter
                           and math.dist(KEY_POSITION[letter], KEY_POSITION[other]) <= NEIGHBOR_DISTANCE))
    for letter in LETTERS
}

# ---- Pinyin initials ----

# The first letter of a syllable is a consonant initial or, for the syllables without one,
# a, o or e. zh, ch and sh are two letters, so a string of initials may hold them.
INITIAL_LETTERS = frozenset("bpmfdtnlgkhjqxrzcsywaoe")
INITIAL_VOWELS = frozenset("aoe")
TWO_LETTER_INITIALS = ("zh", "ch", "sh")

DEFAULTS = {
    # p = sigmoid(points / scale)
    "scale": 6.0,
    # a: parse
    "parse_base": -2.0,          # points of a segment that parses, before the length points
    "length_weight": 0.6,        # points per letter of a segment that parses
    "length_cap": 24,            # letters past this add no more points
    "noparse_base": -8.0,        # points of a segment that does not parse
    "cover_weight": 0.3,         # points per letter of the longest prefix that parses
    "miss_weight": 0.6,          # points lost per letter after that prefix
    # b: English words. A word's strength is -ln(rank + 1) for a word of data/english_words.txt,
    # and ZIPF_TO_STRENGTH * zipf - ZIPF_OFFSET for a word of the shipped English lexicon. The two
    # scales agree at both ends of the list ("the", and Zipf 3.0 at rank 28,827).
    "words": 0,                  # first N words of data/english_words.txt; 0 turns the rule off
    "lexicon": False,            # also use every word of Shared/lexicon-english.bin
    "word_base": 14.0,           # an English word loses word_base + word_slope * strength
    "word_slope": 1.0,
    "word_floor": 1.0,           # an English word always loses at least this many points
    "word_length_cap": 24,       # the length points of an English word stop at this many letters
    "prefix_base": 6.0,          # an open segment that starts an English word loses
    "prefix_slope": 0.5,         # prefix_base + prefix_slope * (strength of its best word), at least 0
    # c: initials
    "initials": False,
    "initials_base": -3.0,       # points of a string of initials, before the length points
    "initials_length": 1.0,      # points per initial (zh, ch, sh count as one)
    "initials_length_cap": 5,
    "initials_vowel": 3.0,       # points lost per a, o or e in the string
    "initials_min_letters": 2,   # a single letter is never a string of initials
    # The rarest English letter pair in a string of initials. The pair table counts each letter
    # pair (with the word start and end as letters) over data/english_words.txt, each word
    # weighted 1 / rank. A string of initials gains pair_weight * (rarity - pair_center) points,
    # where rarity = -log10 of the share of its rarest pair. 0 turns the rule off.
    "pair_weight": 0.0,
    "pair_center": 4.0,
    # d: space awareness
    "space": False,
    "short_letters": 3,          # a closed segment this short or shorter leans English
    "short_weight": 1.5,         # points lost per letter below short_letters + 1
    "long_letters": 6,           # a Pinyin segment this long or longer marks the sentence as Chinese
    "carry_weight": 0.5,         # share of an earlier segment's points that counts after a space
    "carry_cap": 10.0,           # an earlier segment adds at most this many points, or loses at most this many
    # e: keyboard slips
    "slips": False,
    "slip_cost": 3.0,            # points lost per slip the parse needs
    "slip_max": 2,               # a parse that needs more slips than this does not count
    "slip_min_letters": 4,       # shorter segments get no slip parse
    "guard_min_strength": -8.52, # the slip guard looks at English words this strong or stronger (-8.52 is rank 5,000)
    "guard_base": 10.0,          # one slip from an English word loses guard_base + guard_slope * (its strength)
    "guard_slope": 1.0,
    "guard_floor": 0.0,
    # g: Chinese words. The spellings of Shared/pinyin-dictionary.txt with syllables run together
    # ("wo men" becomes "women"), with the frequencies of all words of one spelling added up.
    # A segment that is one of the cn_words most frequent spellings gains
    # cn_weight * max(0, ln(frequency) - cn_center) points.
    "cn_words": 0,               # 0 turns the rule off
    "cn_weight": 1.0,
    "cn_center": 10.0,
    "cn_open_share": 1.0,        # an open segment gets this share of the points: the person may still be typing
}


ENGLISH_LEXICON = benchmark.HERE.parents[1] / "Shared" / "lexicon-english.bin"
PINYIN_DICTIONARY = benchmark.HERE.parents[1] / "Shared" / "pinyin-dictionary.txt"
# A letter pair that no English word holds gets this share, so its rarity is 7.
PAIR_SHARE_FLOOR = 1e-7
# 28 x 28 letter pairs (a-z plus the word start and end), one byte each when shipped.
PAIR_TABLE_BYTES = 28 * 28
ZIPF_TO_STRENGTH = math.log(10)
ZIPF_OFFSET = 17.2


@lru_cache(maxsize=1)
def read_english_lexicon() -> dict[str, float]:
    """The words of Shared/lexicon-english.bin (lexicon format version 2, as written by
    scripts/typing-engine/lexicon_format.py) with their Zipf frequency. Callers must not change
    the returned dict."""
    import struct
    data = ENGLISH_LEXICON.read_bytes()
    magic, version, node_count, word_count, strings_size, _, _, _ = struct.unpack_from("<8I", data, 0)
    if magic != 0x4C4F5544 or version != 2:
        raise ValueError(f"{ENGLISH_LEXICON} is not a lexicon file of version 2")
    words_at = 32 + node_count * 12
    strings_at = len(data) - strings_size
    zipf = {}
    for index in range(word_count):
        offset, log_probability, _ = struct.unpack_from("<Iff", data, words_at + index * 12)
        end = data.index(b"\0", strings_at + offset)
        word = data[strings_at + offset:end].decode("utf-8")
        value = log_probability / math.log(10) + 9
        if value > zipf.get(word, -math.inf):
            zipf[word] = value
    return zipf


@lru_cache(maxsize=1)
def read_chinese_spellings() -> tuple[tuple[str, float], ...]:
    """The spellings of Shared/pinyin-dictionary.txt with syllables run together, each with the
    summed frequency of its words, most frequent first."""
    totals: dict[str, float] = {}
    with PINYIN_DICTIONARY.open(encoding="utf-8") as lines:
        for number, line in enumerate(lines, start=1):
            fields = line.rstrip("\n").split("\t")
            if len(fields) != 3:
                raise ValueError(f"{PINYIN_DICTIONARY}:{number}: expected pinyin<TAB>hanzi<TAB>frequency")
            spelling = fields[0].replace(" ", "")
            totals[spelling] = totals.get(spelling, 0.0) + float(fields[2])
    return tuple(sorted(totals.items(), key=lambda item: -item[1]))


def sigmoid(value: float) -> float:
    if value >= 0:
        return 1.0 / (1.0 + math.exp(-value))
    exp_value = math.exp(value)
    return exp_value / (1.0 + exp_value)


def one_slip_variants(syllable: str) -> set[str]:
    """Every string one keyboard slip makes from the syllable: a neighbor key in place of a letter,
    a dropped letter, a doubled letter, an extra neighbor letter before or after a letter, or two
    swapped letters side by side."""
    variants = set()
    for index, letter in enumerate(syllable):
        for neighbor in NEIGHBORS[letter]:
            variants.add(syllable[:index] + neighbor + syllable[index + 1:])
            variants.add(syllable[:index] + neighbor + syllable[index:])
            variants.add(syllable[:index + 1] + neighbor + syllable[index + 1:])
        if len(syllable) >= 2:
            variants.add(syllable[:index] + syllable[index + 1:])
        variants.add(syllable[:index] + letter + syllable[index:])
        if index + 1 < len(syllable) and syllable[index] != syllable[index + 1]:
            variants.add(syllable[:index] + syllable[index + 1] + syllable[index] + syllable[index + 2:])
    variants.discard(syllable)
    return variants


def slip_sources(typed: str):
    """Every string that one keyboard slip turns into `typed`."""
    for index, letter in enumerate(typed):
        if letter in NEIGHBORS:
            for neighbor in NEIGHBORS[letter]:
                yield typed[:index] + neighbor + typed[index + 1:]
    for index in range(len(typed) + 1):
        for letter in LETTERS:
            yield typed[:index] + letter + typed[index:]
    for index in range(len(typed) - 1):
        if typed[index] == typed[index + 1]:
            yield typed[:index] + typed[index + 1:]
    for index, letter in enumerate(typed):
        if letter not in NEIGHBORS:
            continue
        left = typed[index - 1] if index > 0 else ""
        right = typed[index + 1] if index + 1 < len(typed) else ""
        if (left in NEIGHBORS and letter in NEIGHBORS[left]) or (right in NEIGHBORS and letter in NEIGHBORS[right]):
            yield typed[:index] + typed[index + 1:]
    for index in range(len(typed) - 1):
        first, second = typed[index], typed[index + 1]
        if first != second and first in NEIGHBORS and second in NEIGHBORS:
            yield typed[:index] + second + first + typed[index + 2:]


class RulesDetector(Detector):
    """The shared rule engine. Each variant below sets `name` and `SETTINGS`."""

    name = ""
    SETTINGS: dict = {}

    def __init__(self, overrides: dict | None = None, name: str | None = None):
        unknown = set(self.SETTINGS) - set(DEFAULTS)
        if unknown:
            raise ValueError(f"{type(self).__name__}: unknown settings {sorted(unknown)}")
        self.settings = {**DEFAULTS, **self.SETTINGS, **(overrides or {})}
        unknown = set(self.settings) - set(DEFAULTS)
        if unknown:
            raise ValueError(f"unknown settings {sorted(unknown)}")
        if name is not None:
            self.name = name

    # ---- fitting: the rules learn nothing from labels; fit() only loads the tables ----

    def fit(self, dev_cases: list[dict]) -> None:
        settings = self.settings
        self.syllables = benchmark.pinyin_syllables()
        self.syllable_prefixes = benchmark.pinyin_syllable_prefixes()
        ordered = [line.strip() for line in benchmark.ENGLISH_WORDS_FILE.read_text(encoding="utf-8").splitlines()]
        ordered = [word for word in ordered if word and not word.startswith("#")]
        if settings["words"] > len(ordered):
            raise ValueError(f"words={settings['words']} but data/english_words.txt holds {len(ordered)} words")
        # word -> strength; the higher, the more common the English word
        self.word_strength = {word: -math.log(rank + 1) for rank, word in enumerate(ordered[:settings["words"]], start=1)}
        self.lexicon_size = 0
        if settings["lexicon"]:
            if not settings["words"]:
                raise ValueError("lexicon=True needs words > 0: the lexicon adds to the word list")
            for word, zipf in read_english_lexicon().items():
                strength = ZIPF_TO_STRENGTH * zipf - ZIPF_OFFSET
                if strength > self.word_strength.get(word, -math.inf):
                    self.word_strength[word] = strength
            self.lexicon_size = ENGLISH_LEXICON.stat().st_size
        # prefix -> strength of the strongest word that starts with it
        self.prefix_strength = {}
        for word, strength in self.word_strength.items():
            for end in range(1, len(word) + 1):
                prefix = word[:end]
                if strength > self.prefix_strength.get(prefix, -math.inf):
                    self.prefix_strength[prefix] = strength
        if settings["slips"]:
            if not settings["words"]:
                raise ValueError("slips=True needs words > 0: the slip guard reads the English word list")
            floor = settings["guard_min_strength"]
            self.guard_strength = {word: strength for word, strength in self.word_strength.items() if strength >= floor}
            self.guard_prefix_strength = {prefix: strength for prefix, strength in self.prefix_strength.items() if strength >= floor}
            # One slip changes the length by at most one letter, so a segment two letters longer
            # than every guard word is no slip of any of them.
            self.guard_max_length = max(map(len, self.guard_strength))
            self.syllable_cost = {}
            for syllable in self.syllables:
                for variant in one_slip_variants(syllable):
                    self.syllable_cost.setdefault(variant, 1)
            for syllable in self.syllables:
                self.syllable_cost[syllable] = 0
        self.shipped_words = ordered[:settings["words"]]
        self.chinese_strength = {}
        if settings["cn_words"]:
            most_frequent = read_chinese_spellings()[:settings["cn_words"]]
            self.chinese_strength = {spelling: math.log(frequency) for spelling, frequency in most_frequent}
        self.pair_rarity = None
        if settings["pair_weight"]:
            counts: dict[str, float] = {}
            for rank, word in enumerate(ordered, start=1):
                letters = word.replace("'", "")
                for first, second in zip("^" + letters, letters + "$"):
                    counts[first + second] = counts.get(first + second, 0.0) + 1.0 / rank
            total = sum(counts.values())
            self.pair_rarity = {pair: -math.log10(count / total + PAIR_SHARE_FLOOR) for pair, count in counts.items()}
            self.unseen_pair_rarity = -math.log10(PAIR_SHARE_FLOOR)
        self.slip_table: tuple[str, list[int]] = ("", [0])
        self.segment_cache: dict[tuple[str, bool], tuple[float, bool]] = {}
        self.prefix_cache: dict[str, float] = {}

    def size_bytes(self) -> int:
        """The syllable list and the English word list as text. The shipped English lexicon
        (Shared/lexicon-english.bin, 7,742,846 bytes) is not counted, because the app already
        ships it; engine_native.py counts it the same way."""
        syllables = len("\n".join(sorted(self.syllables)).encode("utf-8"))
        words = len("\n".join(self.shipped_words).encode("utf-8")) if self.shipped_words else 0
        pairs = PAIR_TABLE_BYTES if self.pair_rarity is not None else 0
        # The Chinese word table: each spelling as text with a line end, plus one byte of strength.
        chinese = sum(len(spelling) + 2 for spelling in self.chinese_strength)
        return syllables + words + pairs + chinese

    # ---- parsing ----

    def _reachable(self, letters: str) -> list[bool]:
        reachable = [True] + [False] * len(letters)
        for end in range(1, len(letters) + 1):
            for start in range(max(0, end - benchmark.LONGEST_SYLLABLE), end):
                if reachable[start] and letters[start:end] in self.syllables:
                    reachable[end] = True
                    break
        return reachable

    def longest_parsing_prefix(self, letters: str, open_end: bool) -> int:
        """Letters in the longest prefix of `letters` that splits into whole syllables. With
        open_end, the last syllable may be a syllable prefix."""
        reachable = self._reachable(letters)
        best = 0
        for start in range(len(letters) + 1):
            if not reachable[start]:
                continue
            best = max(best, start)
            if open_end:
                for end in range(start + 1, min(len(letters), start + benchmark.LONGEST_SYLLABLE) + 1):
                    if letters[start:end] in self.syllable_prefixes:
                        best = max(best, end)
        return best

    def slip_parse_cost(self, letters: str, open_end: bool) -> int:
        """The fewest keyboard slips after which `letters` splits into syllables. A syllable with
        one slip costs 1. An open segment may end in a syllable prefix at no cost."""
        infinity = 99
        longest = benchmark.LONGEST_SYLLABLE + 1
        # The table of letters[:n] is the start of the table of letters, and the runner types the
        # prefixes of a stream in order, so the table of the last call is reused when it fits.
        last_letters, last_cost = self.slip_table
        if last_letters and letters.startswith(last_letters):
            cost = last_cost + [infinity] * (len(letters) - len(last_letters))
            first_end = len(last_letters) + 1
        else:
            cost = [0] + [infinity] * len(letters)
            first_end = 1
        for end in range(first_end, len(letters) + 1):
            best = infinity
            for start in range(max(0, end - longest), end):
                if cost[start] >= best:
                    continue
                piece_cost = self.syllable_cost.get(letters[start:end])
                if piece_cost is not None and cost[start] + piece_cost < best:
                    best = cost[start] + piece_cost
            cost[end] = best
        self.slip_table = (letters, cost)
        result = cost[len(letters)]
        if open_end:
            for start in range(max(0, len(letters) - benchmark.LONGEST_SYLLABLE), len(letters)):
                if cost[start] < result and letters[start:] in self.syllable_prefixes:
                    result = cost[start]
        return result

    @staticmethod
    def initials_count(letters: str) -> int:
        """How many syllables a string of initials stands for, with zh, ch and sh read as one
        initial; 0 when a letter cannot start a syllable."""
        if not letters or any(letter not in INITIAL_LETTERS for letter in letters):
            return 0
        count, index = 0, 0
        while index < len(letters):
            index += 2 if letters[index:index + 2] in TWO_LETTER_INITIALS else 1
            count += 1
        return count

    # ---- points ----

    def segment_points(self, segment: str, closed: bool) -> tuple[float, bool]:
        """Points of one segment, and whether the segment is a long Pinyin segment."""
        key = (segment, closed)
        cached = self.segment_cache.get(key)
        if cached is not None:
            return cached
        settings = self.settings
        letters = segment.replace("'", "")
        length = len(letters)
        parses = benchmark.parses_as_pinyin(segment, open_end=not closed)
        strength = self.word_strength.get(segment) if settings["words"] else None
        length_cap = settings["length_cap"] if strength is None else min(settings["length_cap"], settings["word_length_cap"])

        if parses:
            points = settings["parse_base"] + settings["length_weight"] * min(length, length_cap)
        else:
            covered = self.longest_parsing_prefix(letters, open_end=not closed)
            points = settings["noparse_base"] + settings["cover_weight"] * covered - settings["miss_weight"] * (length - covered)
        pinyin_like = parses

        if settings["slips"] and not parses and "'" not in segment and length >= settings["slip_min_letters"]:
            slips = self.slip_parse_cost(letters, open_end=not closed)
            if slips <= settings["slip_max"]:
                slip_points = (settings["parse_base"] + settings["length_weight"] * min(length, length_cap)
                               - settings["slip_cost"] * slips)
                if slip_points > points:
                    points = slip_points
                pinyin_like = True

        if settings["initials"] and not parses and len(letters) >= settings["initials_min_letters"]:
            count = self.initials_count(letters)
            if count:
                vowels = sum(letter in INITIAL_VOWELS for letter in letters)
                initials_points = (settings["initials_base"] + settings["initials_length"] * min(count, settings["initials_length_cap"])
                                   - settings["initials_vowel"] * vowels)
                if self.pair_rarity is not None:
                    rarity = max(self.pair_rarity.get(first + second, self.unseen_pair_rarity)
                                 for first, second in zip("^" + letters, letters + "$"))
                    initials_points += settings["pair_weight"] * (rarity - settings["pair_center"])
                if initials_points > points:
                    points = initials_points

        if settings["words"]:
            if strength is not None:
                points -= max(settings["word_floor"], settings["word_base"] + settings["word_slope"] * strength)
                pinyin_like = False
            elif not closed:
                prefix_strength = self.prefix_strength.get(segment)
                if prefix_strength is not None:
                    points -= max(0.0, settings["prefix_base"] + settings["prefix_slope"] * prefix_strength)
            if strength is None and settings["slips"] and len(segment) - 1 <= self.guard_max_length:
                table = self.guard_strength if closed else self.guard_prefix_strength
                best = max((table[source] for source in slip_sources(segment) if source in table), default=None)
                if best is not None:
                    points -= max(settings["guard_floor"], settings["guard_base"] + settings["guard_slope"] * best)

        if self.chinese_strength:
            chinese = self.chinese_strength.get(segment)
            if chinese is not None:
                share = 1.0 if closed else settings["cn_open_share"]
                points += share * settings["cn_weight"] * max(0.0, chinese - settings["cn_center"])

        if settings["space"] and closed and length <= settings["short_letters"]:
            points -= settings["short_weight"] * (settings["short_letters"] + 1 - length)

        result = (points, pinyin_like and length >= settings["long_letters"])
        self.segment_cache[key] = result
        return result

    def points(self, prefix: str) -> float:
        settings = self.settings
        closed = prefix.endswith(" ")
        segments = prefix.rstrip(" ").split(" ")
        current = segments[-1]
        if not settings["space"]:
            return self.segment_points(current, closed)[0]
        earlier = segments[:-1]
        long_before = False
        carry = 0.0
        cap = settings["carry_cap"]
        for segment in earlier:
            segment_points, is_long = self.segment_points(segment, True)
            long_before = long_before or is_long
            carry += settings["carry_weight"] * max(-cap, min(cap, segment_points))
        points, _ = self.segment_points(current, closed)
        if long_before and closed and len(current.replace("'", "")) <= settings["short_letters"]:
            # A short word after a long Pinyin segment is a Chinese word commit: undo the lean.
            points += settings["short_weight"] * (settings["short_letters"] + 1 - len(current.replace("'", "")))
        return points + carry

    def p_chinese(self, prefix: str) -> float:
        cached = self.prefix_cache.get(prefix)
        if cached is None:
            cached = sigmoid(self.points(prefix) / self.settings["scale"])
            self.prefix_cache[prefix] = cached
        return cached


# ---- The variants the runner can load ----

# Each variant's settings come from its own coordinate search on the dev half
# (rules_tune.py --search, objective: mean first-space Pinyin recall over the 0.5%, 1% and 2%
# targets). A setting outside that search keeps its value in DEFAULTS.

class RulesA(RulesDetector):
    name = "rules_a_parse"
    SETTINGS = {"parse_base": -3.0, "length_weight": 0.4, "noparse_base": -6.0, "cover_weight": 0.5, "miss_weight": 0.3}


B_SETTINGS = {"parse_base": -3.0, "length_weight": 0.4, "word_base": 14.0, "word_slope": 0.75, "word_length_cap": 3}


class RulesB(RulesDetector):
    name = "rules_b_words28k"
    SETTINGS = {**B_SETTINGS, "words": 28827}


class RulesB10k(RulesDetector):
    name = "rules_b_words10k"
    SETTINGS = {**B_SETTINGS, "words": 10000}


class RulesB3k(RulesDetector):
    name = "rules_b_words3k"
    SETTINGS = {**B_SETTINGS, "words": 3000}


class RulesB1k(RulesDetector):
    name = "rules_b_words1k"
    SETTINGS = {**B_SETTINGS, "words": 1000}


class RulesC(RulesDetector):
    name = "rules_c_initials"
    SETTINGS = {"words": 28827, "initials": True,
                "initials_base": -4.0, "initials_length": 0.75, "initials_vowel": 6.0, "pair_weight": 1.5,
                "word_base": 16.0, "word_slope": 1.0, "word_length_cap": 3}


class RulesD(RulesDetector):
    name = "rules_d_space"
    SETTINGS = {"words": 28827, "initials": True, "space": True,
                "initials_base": -2.0, "initials_length": 0.75, "initials_vowel": 6.0, "pair_weight": 0.5,
                "short_letters": 3, "short_weight": 1.5, "carry_weight": 0.5, "word_length_cap": 3}


class RulesE(RulesDetector):
    name = "rules_e_slips"
    SETTINGS = {"words": 28827, "initials": True, "space": True, "slips": True,
                "parse_base": -2.0, "length_weight": 0.6,
                "word_base": 14.0, "word_slope": 1.0, "word_length_cap": 5,
                "initials_base": -1.0, "initials_length": 1.0, "initials_vowel": 6.0, "pair_weight": 0.5,
                "short_letters": 3, "short_weight": 0.5,
                "slip_cost": 3.0, "slip_min_letters": 5,
                "guard_base": 10.0, "guard_slope": 1.0, "guard_min_strength": -8.52}


class RulesF(RulesDetector):
    name = "rules_f_lexicon"
    SETTINGS = {"words": 28827, "lexicon": True, "initials": True, "space": True, "slips": True,
                "parse_base": -1.0, "length_weight": 0.6,
                "word_base": 16.0, "word_slope": 1.0, "word_length_cap": 3, "prefix_base": 9.0,
                "initials_base": -3.0, "initials_length": 1.0, "initials_vowel": 6.0, "pair_weight": 1.0,
                "short_letters": 3, "short_weight": 0.5,
                "slip_cost": 5.0, "slip_min_letters": 6,
                "guard_base": 10.0, "guard_slope": 1.0, "guard_min_strength": -10.3}


class RulesG(RulesDetector):
    name = "rules_g_chinese_words"
    # cn_open_share, prefix_base and prefix_slope change only open segments. A second search on
    # dev set them for the two-step policy: more early switches at the same recall.
    SETTINGS = {"words": 28827, "lexicon": True, "initials": True, "space": True, "slips": True, "cn_words": 20000,
                "parse_base": -2.0, "length_weight": 0.6,
                "word_base": 16.0, "word_slope": 1.25, "word_length_cap": 5, "prefix_base": 9.0, "prefix_slope": 0.5,
                "initials_base": -1.0, "initials_length": 1.0, "initials_vowel": 6.0, "pair_weight": 1.5,
                "short_letters": 3, "short_weight": 1.5,
                "slip_cost": 3.0, "slip_min_letters": 4,
                "guard_base": 10.0, "guard_slope": 1.0, "guard_min_strength": -10.3,
                "cn_weight": 1.5, "cn_center": 9.0, "cn_open_share": 0.5}
