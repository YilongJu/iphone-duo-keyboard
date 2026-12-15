"""The simulated person and the keyboard rules that stage A (replay.py) and stage B (stage_b.py)
share: the old exact-letters memory, the model rule, the pick loop, the store updates, the
personal table and the metrics.

Keyboard rules copied here, with the code they copy:
- Old memory: PinyinEngine.learn and learnedWords (Shared/PinyinEngine.swift, "Learning"): the
  last 4 picks per key, 3000 keys, words of at most 8 characters; learned on every pick
  (KeyboardTextController.selectCandidate, also for candidate 0 committed by space) and on the
  joined phrase when several picks empty the buffer. Its words lead the candidate list.
- Model rule: ChineseRerankRule.choose with weight 0.5 and margin 0, plus personal_weight * p
  (docs/personal-word-counts-design.md, "Ranking outside the engine"). The model is asked only
  for 2 readings or more (PinyinEngine.readingsForTheModel).
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import store as store_module
from common import MODEL_MARGIN, MODEL_WEIGHT, first_character_accuracy, right_start, syllable_ends

STORE_FIELDS = [f.name for f in store_module.Settings.__dataclass_fields__.values()]
HARNESS_FIELDS = ["old_memory", "personal_weight", "rebuild_every", "use_previous",
                  "count_first", "increment_by", "min_chars", "short_scale", "short_fixed_full", "min_fixes",
                  "pairs_across_units"]
INCREMENT_BY = ("unit", "word")


@dataclass(frozen=True)
class Setting:
    """The harness fields of README.md, "Settings file". The fields from count_first on decide
    which store entries reach the personal table; they act in the simulation's store-to-table
    step and leave the store itself (store.py, PersonalWords.swift) as it is."""
    name: str
    old_memory: bool
    personal_weight: float
    rebuild_every: int
    use_previous: bool
    count_first: bool          # False: a unit whose first candidate was right teaches the store nothing
    increment_by: str          # "unit": one increment for all words; "word": pick_increment only for fixed words
    min_chars: int             # a word with fewer characters is a short word
    short_scale: float         # factor on the value of a short word
    short_fixed_full: bool     # True: a short word fixed at least once gets its full value
    min_fixes: int             # a word gets a value only after this many fixes
    pairs_across_units: bool   # stage A: the previous unit's last word forms a pair with a reading's first word
    store: store_module.Settings | None


def read_settings(document: dict) -> tuple[list[Setting], str]:
    """Settings file: {"defaults": {...}, "baseline": name, "settings": [{"name": ..., ...}]}.
    Each setting takes the defaults and overrides them; "store": null turns the store off, and a
    store object overrides defaults.store. Every field must be given somewhere; the harness adds
    no value of its own."""
    defaults = document["defaults"]
    result = []
    names = set()
    for raw in document["settings"]:
        merged = {key: defaults[key] for key in HARNESS_FIELDS if key in defaults}
        merged.update({key: raw[key] for key in HARNESS_FIELDS if key in raw})
        unknown = set(raw) - set(HARNESS_FIELDS) - {"name", "store"}
        if unknown:
            raise ValueError(f"setting {raw.get('name')} has unknown fields {sorted(unknown)}")
        missing = [key for key in HARNESS_FIELDS if key not in merged]
        if missing:
            raise ValueError(f"setting {raw['name']} lacks {missing}")
        store_settings = None
        if raw.get("store", "absent") is not None:
            values = dict(defaults["store"])
            values.update(raw.get("store") or {})
            unknown = set(values) - set(STORE_FIELDS)
            if unknown:
                raise ValueError(f"setting {raw['name']} has unknown store fields {sorted(unknown)}")
            missing = [key for key in STORE_FIELDS if key not in values]
            if missing:
                raise ValueError(f"setting {raw['name']} lacks store fields {missing}")
            if values["min_uses"] != int(values["min_uses"]) or values["capacity"] != int(values["capacity"]):
                raise ValueError("min_uses and capacity must be whole numbers")
            values["min_uses"] = int(values["min_uses"])
            values["capacity"] = int(values["capacity"])
            store_settings = store_module.Settings(**values)
            store_settings.validate()
        if raw["name"] in names:
            raise ValueError(f"two settings are named {raw['name']}")
        names.add(raw["name"])
        rebuild = merged["rebuild_every"]
        if rebuild != int(rebuild) or rebuild < 1:
            raise ValueError("rebuild_every must be a whole number, 1 or more")
        name = raw["name"]
        for key in ("old_memory", "use_previous", "count_first", "short_fixed_full", "pairs_across_units"):
            if not isinstance(merged[key], bool):
                raise ValueError(f"setting {name}: {key} must be true or false")
        if merged["increment_by"] not in INCREMENT_BY:
            raise ValueError(f"setting {name}: increment_by must be one of {INCREMENT_BY}")
        for key in ("min_chars", "min_fixes"):
            value = merged[key]
            if isinstance(value, bool) or value != int(value) or value < (1 if key == "min_chars" else 0):
                raise ValueError(f"setting {name}: {key} must be a whole number, "
                                 f"{1 if key == 'min_chars' else 0} or more")
        short_scale = float(merged["short_scale"])
        if not 0.0 <= short_scale <= 1.0:
            raise ValueError(f"setting {name}: short_scale must be from 0 to 1")
        if (store_settings is not None and store_settings.mode == store_module.INTERPOLATE
                and short_scale not in (0.0, 1.0)):
            # In mode interpolate a value is a log probability, and a factor on it has no meaning.
            raise ValueError(f"setting {name}: mode interpolate takes short_scale 0 or 1 only")
        result.append(Setting(name, merged["old_memory"], float(merged["personal_weight"]),
                              int(rebuild), merged["use_previous"], merged["count_first"],
                              merged["increment_by"], int(merged["min_chars"]), short_scale,
                              merged["short_fixed_full"], int(merged["min_fixes"]),
                              merged["pairs_across_units"], store_settings))
    baseline = document["baseline"]
    if baseline not in names:
        raise ValueError(f"the baseline {baseline} is not a setting")
    return result, baseline


class OldMemory:
    """PinyinEngine.learnedWords with the C typing engine present."""
    WORDS_PER_KEY = 4
    KEY_LIMIT = 3000
    LONGEST = 8

    def __init__(self) -> None:
        self.words: dict[str, list[str]] = {}

    def learn(self, spelling: str, word: str) -> None:
        keys = []
        syllable_count = len(spelling.split(" "))
        if 1 <= syllable_count <= self.LONGEST and syllable_count == len(word):
            keys.append(spelling)
        letters = spelling.replace(" ", "")
        if letters and len(word) <= self.LONGEST and letters not in keys:
            keys.append(letters)
        for key in keys:
            words = list(self.words.get(key, []))
            if words and words[0] == word:
                continue
            if word in words:
                words.remove(word)
            words.insert(0, word)
            if key not in self.words and len(self.words) >= self.KEY_LIMIT:
                # Swift drops `learnedWords.keys.first`, an arbitrary key; this drops the oldest key.
                del self.words[next(iter(self.words))]
            self.words[key] = words[:self.WORDS_PER_KEY]

    def lookup(self, letters: str) -> list[str]:
        return self.words.get(letters, [])


class Personal:
    """The personal store of one person and the personal table built from it, by word number."""

    def __init__(self, setting: "Setting") -> None:
        self.setting = setting
        self.settings = setting.store
        self.store = store_module.PersonalWords(setting.store)
        self.rebuild_every = setting.rebuild_every
        self.key_of: dict[int, str] = {}        # word number -> store key
        self.number_of: dict[str, int] = {}
        self.word_lp: dict[int, float] = {}     # word number -> duo_word_log_probability
        self.words: dict[int, float] = {}       # the table: word number -> value
        self.pairs: dict[tuple[int, int], float] = {}
        # Store key -> units in which the first candidate had another text at the word's place.
        # Kept outside the store, so it outlives an entry that the capacity drops.
        self.fixes: dict[str, int] = {}
        self.units = 0
        self.version = 0                        # rises on every change of the table

    def _word(self, number: int) -> None:
        key = self.key_of[number]
        value = self.store.word_value(key, lambda: self.word_lp[number])
        if value is not None:
            value = self._gate(key, value)
        if value is None:
            self.words.pop(number, None)
        else:
            self.words[number] = value

    def _gate(self, key: str, value: float) -> float | None:
        """The table rules of the setting (min_fixes, min_chars, short_scale, short_fixed_full) on
        the value that the store gives. Pair values pass unchanged."""
        s = self.setting
        fixes = self.fixes.get(key, 0)
        if fixes < s.min_fixes:
            return None
        if len(key.split(store_module.FIELD_SEPARATOR)[2]) < s.min_chars:
            if s.short_fixed_full and fixes >= 1:
                return value
            if s.short_scale == 0.0:
                return None
            if s.short_scale != 1.0:
                return value * s.short_scale
        return value

    def register(self, words: list[tuple[int, str]]) -> None:
        """Records the key of each word number, also for a unit that teaches the store nothing, so a
        later pair can name its previous word."""
        for number, key in words:
            known = self.key_of.get(number)
            if known is not None and known != key:
                raise AssertionError(f"word {number} has two keys {known!r} {key!r}")
            self.key_of[number] = key
            self.number_of[key] = number

    def _pair(self, previous: int, number: int) -> None:
        value = self.store.pair_value(self.key_of[previous], self.key_of[number])
        if value is None:
            self.pairs.pop((previous, number), None)
        else:
            self.pairs[(previous, number)] = value

    def learn(self, words: list[tuple[int, str]], previous: int | None, increments: list[float],
              fixed: list[bool]) -> None:
        """words: (word number, key) of the unit; previous: the number of the previous word;
        increments and fixed: one per word. Words with different increments go to the store as
        consecutive commits, each with the word before it as previous word; settle() counts a
        commit of several words in exactly this way, so equal increments give the same store."""
        if not (len(words) == len(increments) == len(fixed)):
            raise AssertionError("words, increments and fixed differ in length")
        self.register(words)
        for (_, key), was_fixed in zip(words, fixed):
            if was_fixed:
                self.fixes[key] = self.fixes.get(key, 0) + 1
        start = 0
        last_key = self.key_of[previous] if previous is not None else None
        while start < len(words):
            end = start + 1
            while end < len(words) and increments[end] == increments[start]:
                end += 1
            keys = [key for _, key in words[start:end]]
            self.store.commit(keys, last_key, increments[start])
            self.store.settle()
            last_key = keys[-1]
            start = end
        self.units += 1
        if self.units % self.rebuild_every == 0:
            self.rebuild()
        else:
            last = previous
            for number, _ in words:
                self._word(number)
                if last is not None:
                    self._pair(last, number)
                last = number
        self.version += 1

    def rebuild(self) -> None:
        """Every value again from the store, for every entry the store holds."""
        self.words = {}
        self.pairs = {}
        for key in self.store.word_keys():
            self._word(self.number_of[key])
        for previous, word in self.store.pair_keys():
            self._pair(self.number_of[previous], self.number_of[word])

    def word_value(self, number: int) -> float | None:
        return self.words.get(number)

    def engine_table(self) -> tuple[dict[int, float], dict[tuple[int, int], float]]:
        """The table in the engine's form (Engine/duo_engine.h): every pair word is also a word, with
        0 (mode 1) or -inf (mode 2) when it has no value of its own."""
        interpolate = self.settings.mode == store_module.INTERPOLATE
        words = dict(self.words)
        for _, word in self.pairs:
            if word not in words:
                words[word] = -math.inf if interpolate else 0.0
        return words, dict(self.pairs)


def personal_part(seg, personal: Personal | None, previous: int | None = None) -> float:
    """Stage A: the change that the personal values make to one reading's words. Mode 1 adds the
    word and pair values. Mode interpolate is approximate here: the word's own log probability in
    the lexicon stands in for the context log probability that the engine mixes."""
    if personal is None or not seg:
        return 0.0
    words, pairs = personal.words, personal.pairs
    s = personal.settings
    total = 0.0
    last = previous
    if s.mode != store_module.INTERPOLATE:
        for number, _ in seg:
            value = words.get(number)
            if value is not None:
                total += value
            if last is not None:
                pair = pairs.get((last, number))
                if pair is not None:
                    total += pair
            last = number
        return total
    lam, beta = s.lambda_, s.beta
    for number, _ in seg:
        value = words.get(number)
        pair = pairs.get((last, number)) if last is not None else None
        if value is not None or pair is not None:
            p = (1 - beta) * (math.exp(value) if value is not None else 0.0) + \
                (beta * math.exp(pair) if pair is not None else 0.0)
            lp = personal.word_lp[number]
            mixed = math.log((1 - lam) * math.exp(lp) + lam * p) if p > 0 else lp
            total += max(0.0, mixed - lp)
        last = number
    return total


def model_choice(scores: list[float], numbers: list[float | None], parts: list[float], weight: float) -> int:
    """ChineseRerankRule.choose on c = e + 0.5 l + weight * p, where e already holds p."""
    if len(scores) < 2:
        return 0
    if any(n is None for n in numbers):
        raise AssertionError("a reading lacks its model number")
    combined = [e + MODEL_WEIGHT * l + weight * p for e, l, p in zip(scores, numbers, parts)]
    best = 0
    for index in range(len(combined)):
        if combined[index] > combined[best]:
            best = index
    return best if combined[best] > combined[0] + MODEL_MARGIN else 0


@dataclass
class UnitResult:
    first_right: bool
    picks: int
    failure: bool
    missing_step: bool
    char_right: int
    chars: int
    first: str
    rank: int | None = None   # 1-based place of the whole intended text in the first list; None when absent


@dataclass
class PersonResult:
    units: list = field(default_factory=list)     # UnitResult per unit
    letters: list = field(default_factory=list)   # letters per unit
    occurrence: list = field(default_factory=list)
    fixed_before: list = field(default_factory=list)


def type_unit(letters: str, text: str, syllables: list[str], step_at, old: OldMemory | None) -> UnitResult:
    """The simulated person types one unit. step_at(offset_chars, rest_letters) gives
    (candidate list in keyboard order, keyboard first candidate text) for the rest of the letters,
    or None when the data of that step does not exist (stage A only). A candidate is (text,
    consumed letters). The old memory's words lead the list when old is given."""
    ends = syllable_ends(syllables)
    offset = 0
    picks = 0
    first_text = None
    first_right = False
    rank = None
    session: list[tuple[str, str]] = []
    failure = False
    missing = False
    while True:
        rest_letters = letters[ends[offset]:]
        rest_text = text[offset:]
        rest_ends = [e - ends[offset] for e in ends[offset:]]
        learned = old.lookup(rest_letters) if old is not None else []
        got = step_at(offset, rest_letters)
        if got is None:
            missing = True
            picks += 1
            break
        candidates, keyboard_first = got
        listing = [(w, len(rest_letters)) for w in learned] + candidates
        first = learned[0] if learned else keyboard_first
        if first_text is None:
            first_text = first
            texts = [w for w, _ in listing]
            if first in texts:
                texts.remove(first)
            texts.insert(0, first)
            rank = texts.index(rest_text) + 1 if rest_text in texts else None
        if first == rest_text:
            if offset == 0:
                first_right = True
            if old is not None:
                old.learn(rest_letters, first)
            session.append((rest_letters, first))
            break
        best = None
        best_length = 0
        for candidate_text, consumed in listing:
            n = right_start(candidate_text, consumed, rest_text, rest_ends)
            if n > best_length:
                best, best_length = (candidate_text, consumed), n
        if best is None:
            failure = True
            session = []
            break
        picks += 1
        if old is not None:
            old.learn(rest_letters[:best[1]], best[0])
        session.append((rest_letters[:best[1]], best[0]))
        offset += best_length
        if offset == len(text):
            break
    if old is not None and len(session) > 1 and not failure and not missing:
        old.learn(" ".join(s for s, _ in session), "".join(w for _, w in session))
    right, chars = first_character_accuracy(first_text or "", text)
    return UnitResult(first_right, picks, failure, missing, right, chars, first_text or "", rank)


def fixed_words(words: list[tuple[int, str]], first: str, text: str) -> list[bool]:
    """Per word of the intended text: True when the first candidate had another text at the word's
    characters (a shorter first candidate counts as another text). The keyboard knows the same:
    the first candidate it showed and the text the person committed."""
    fixed = []
    start = 0
    for _, key in words:
        word = key.split(store_module.FIELD_SEPARATOR)[2]
        end = start + len(word)
        if text[start:end] != word:
            raise AssertionError(f"the words of {text!r} do not spell it")
        fixed.append(first[start:end] != word)
        start = end
    if start != len(text):
        raise AssertionError(f"the words of {text!r} do not cover it")
    return fixed


def learn_unit(personal: Personal, setting: Setting, words: list[tuple[int, str]], previous: int | None,
               unit: UnitResult, text: str) -> None:
    """The store update after a unit (README.md, step 5), with count_first and increment_by."""
    s = setting.store
    if unit.first_right:
        if not setting.count_first:
            personal.register(words)
            return
        personal.learn(words, previous, [s.default_increment] * len(words), [False] * len(words))
        return
    fixed = fixed_words(words, unit.first, text)
    if setting.increment_by == "unit":
        increments = [s.pick_increment] * len(words)
    else:
        increments = [s.pick_increment if f else s.default_increment for f in fixed]
    personal.learn(words, previous, increments, fixed)


def summarize(results: list[PersonResult], baseline: list[PersonResult] | None) -> dict:
    units = [u for r in results for u in r.units]
    n = len(units)
    out = {
        "units": n,
        "first_accuracy": sum(u.first_right for u in units) / n,
        "top_k_accuracy": {str(k): sum(u.rank is not None and u.rank <= k for u in units) / n for k in range(1, 9)},
        "picks_per_unit": sum(u.picks for u in units) / n,
        "char_accuracy": sum(u.char_right for u in units) / sum(u.chars for u in units),
        "failures": sum(u.failure for u in units) / n,
        "missing_steps": sum(u.missing_step for u in units),
    }
    repeat = [(u, f) for r in results for u, f in zip(r.units, r.fixed_before) if f]
    out["repeat_units"] = len(repeat)
    out["repeat_error_rate"] = (sum(not u.first_right for u, _ in repeat) / len(repeat)) if repeat else None
    by_n = {}
    for label, test in (("1", lambda k: k == 1), ("2", lambda k: k == 2), ("3", lambda k: k == 3), ("4+", lambda k: k >= 4)):
        chosen = [u for r in results for u, k in zip(r.units, r.occurrence) if test(k)]
        by_n[label] = {"units": len(chosen),
                       "first_accuracy": (sum(u.first_right for u in chosen) / len(chosen)) if chosen else None}
    out["by_occurrence"] = by_n
    if baseline is not None:
        harm = help_ = 0
        for r, b in zip(results, baseline):
            if len(r.units) != len(b.units):
                raise AssertionError("a setting and the baseline typed different units")
            for u, v in zip(r.units, b.units):
                if v.first_right and not u.first_right:
                    harm += 1
                elif u.first_right and not v.first_right:
                    help_ += 1
        out["right_to_wrong"] = harm / n
        out["wrong_to_right"] = help_ / n
    return out
