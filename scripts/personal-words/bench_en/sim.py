"""Shared parts of the English benchmark of the personal store (docs/personal-word-counts-design.md,
section "Benchmark"): the per-person typing simulation, the two engine back ends, the model
views and the metrics.

The simulated person types each sentence of the noisy typed version of a stream, token by token
(a token is a run of text between spaces). At each terminator the keyboard corrects the last word
with the Python copy of correctLastWord in scripts/lm-rerank/rerank.py (`type_case`), the
keyboard's filters (WordsKeptAsTyped, PreferredCapitals.keepingNewWords) and the SmolLM2 rule
`rerank.choose` with `rerank.KEYBOARD_RULE`. The text before each token is the intended text: the
person fixes every wrong word before going on. A two-word span happens only after a token that
came out right, because a fix by hand ends the keyboard's memory of the last word.

Only the standard library is used, because the WSL Python has no numpy.
"""
from __future__ import annotations

import json
import math
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts" / "lm-rerank"))
sys.path.insert(0, str(ROOT / "scripts" / "lm-keyboard"))
sys.path.insert(0, str(ROOT / "scripts" / "personal-words" / "engine"))
sys.path.insert(0, str(ROOT / "scripts" / "personal-words" / "store"))
import rerank  # noqa: E402
import harness_trace  # noqa: E402
import store as personal_store  # noqa: E402

STREAMS = ROOT / "build" / "personal-words" / "streams"
OUT = ROOT / "build" / "personal-words" / "bench_en"

# The keyboard's rule (KeyboardLanguageModel.rule), with marginToTypedUnknown 12, and the
# prompt format of the shipped file (harness_trace.PROMPT_FORMAT, "typed").
RULE = rerank.KEYBOARD_RULE
PROMPT_FORMAT = harness_trace.PROMPT_FORMAT
LATIN_WORD = re.compile(r"[A-Za-z]+(?:'[A-Za-z]+)*")  # LATIN_WORD of scripts/personal-words/data/build_streams.py
# The text before a token that the model reads. lm_score keeps the last 96 tokens, so a cut at a
# space this far back gives the same window.
CONTEXT_CHARACTERS = 1000
# Engine settings of duo_engine.c for English: margin_known, margin_unknown.
MARGIN_KNOWN = 5.0
MARGIN_UNKNOWN = 0.0
READING_POOL = 64 * 8   # READING_POOL of duo_engine.c (MAX_BEAM * 8)
LIST_SIZE = 8           # EnglishReranker.readingCount
LM_EXTRA = 4            # model numbers for the 4 pool readings after the first 8 as well
PREDICTION_DEPTH = 50   # predicted words kept per call in the precompute
STRIP_SIZES = (1, 2, 3, 4, 5, 6)
STRIP_LETTERS = (1, 2)


class CacheMiss(Exception):
    pass


# ---- Streams ----

@dataclass
class Token:
    clean: str
    typed: str
    clean_words: list[str]
    typed_words: list[str]
    # Offset of each word inside the clean token, for the text before a word.
    offsets: list[int]


def tokens_of(sentence: dict) -> list[Token] | None:
    """The tokens of a sentence, with the typed version of each word put in place. None when the
    words of the text do not match the sentence's word list."""
    words, typed = sentence["words"], sentence["typed"]
    if len(words) != len(typed):
        return None
    tokens, index = [], 0
    for clean in sentence["text"].split():
        spans = list(LATIN_WORD.finditer(clean))
        pieces, last, clean_words, typed_words, offsets = [], 0, [], [], []
        for match in spans:
            if index >= len(words) or match.group(0) != words[index]:
                return None
            pieces.append(clean[last:match.start()])
            pieces.append(typed[index])
            clean_words.append(words[index])
            typed_words.append(typed[index])
            offsets.append(match.start())
            last = match.end()
            index += 1
        pieces.append(clean[last:])
        tokens.append(Token(clean, "".join(pieces), clean_words, typed_words, offsets))
    if index != len(words):
        return None
    return tokens


def load_stream(path: Path) -> list[dict]:
    with path.open(encoding="utf-8") as file:
        units = [json.loads(line) for line in file]
    if any(unit["kind"] != "sentence" for unit in units):
        raise SystemExit(f"{path} is not an English stream")
    return units


def persons(corpus: str, split: str) -> list[Path]:
    return sorted((STREAMS / corpus / split).glob("*.jsonl"))


def cut_context(text: str) -> str:
    if len(text) <= CONTEXT_CHARACTERS:
        return text
    tail = text[-CONTEXT_CHARACTERS:]
    space = tail.find(" ")
    return tail[space + 1:] if space >= 0 else tail


# ---- Store and values ----

def store_settings(spec: dict) -> personal_store.Settings:
    values = dict(spec)
    if "lambda" in values:
        values["lambda_"] = values.pop("lambda")
    return personal_store.Settings(**values)


class Values:
    """The personal values of the current store state, by lower-case text, as the engine table
    holds them (mode 1: word value plus pair value)."""

    def __init__(self, store: personal_store.PersonalWords | None, lexicon: dict):
        self.store = store
        self.lexicon = lexicon  # lower-case word -> (number, log probability) or None
        self.memo: dict = {}

    def reset(self) -> None:
        self.memo = {}

    def number(self, word: str):
        if word not in self.lexicon:
            raise CacheMiss(f"word {word!r} is not in the lexicon map")
        entry = self.lexicon[word]
        return None if entry is None else entry[0]

    def word(self, word: str) -> float | None:
        key = ("w", word)
        if key not in self.memo:
            entry = self.lexicon.get(word)
            value = None
            if self.store is not None and entry is not None:
                value = self.store.word_value(personal_store.en_key(word), lambda: entry[1])
            self.memo[key] = value
        return self.memo[key]

    def pair(self, previous: str, word: str) -> float | None:
        key = ("p", previous, word)
        if key not in self.memo:
            value = None
            if (self.store is not None and self.lexicon.get(previous) is not None
                    and self.lexicon.get(word) is not None):
                value = self.store.pair_value(personal_store.en_key(previous), personal_store.en_key(word))
            self.memo[key] = value
        return self.memo[key]

    def change(self, previous: str | None, word: str) -> float:
        """The change that the engine makes to the log probability of `word` after `previous`
        in mode 1 (additive): word value plus pair value, each 0 when the table lacks it."""
        if self.store is None:
            return 0.0
        own = self.word(word)
        pair = self.pair(previous, word) if previous is not None else None
        return (own or 0.0) + (pair or 0.0)

    def reading_part(self, previous_word: str, text: str) -> float:
        """The personal part of a reading: the sum of the changes along its words. A word outside
        the lexicon adds 0 and leaves no word before the next one, as in score_as_typed."""
        if self.store is None:
            return 0.0
        words = text.split(" ")
        if words and words[-1].endswith(",") and len(words[-1]) > 1:
            words[-1] = words[-1][:-1]  # the reading of the last letter as a comma
        previous = previous_word if previous_word and self.lexicon.get(previous_word) is not None else None
        total = 0.0
        for word in words:
            word = word.lower()
            if word not in self.lexicon:
                raise CacheMiss(f"word {word!r} of reading {text!r} is not in the lexicon map")
            if self.lexicon[word] is None:
                previous = None
                continue
            total += self.change(previous, word)
            previous = word
        return total

    def table(self):
        """The engine table: word number -> value, (previous, word) -> value (mode 1)."""
        if self.store is None:
            return None
        words, pairs = {}, {}
        for key in self.store.word_keys():
            text = key.split("\x1f", 1)[1]
            entry = self.lexicon.get(text)
            if entry is None:
                continue
            value = self.word(text)
            if value is not None:
                words[entry[0]] = value
        for previous_key, word_key in self.store.pair_keys():
            previous, word = previous_key.split("\x1f", 1)[1], word_key.split("\x1f", 1)[1]
            value = self.pair(previous, word)
            if value is None:
                continue
            p, w = self.lexicon.get(previous), self.lexicon.get(word)
            pairs[(p[0], w[0])] = value
            words.setdefault(w[0], 0.0)
        return words, pairs


# ---- Model views ----

class CachedModel:
    """The model numbers of the precompute, in the interface of rerank.LanguageModel that
    rerank.choose uses. `live` is an optional rerank.LanguageModel for numbers the cache lacks."""

    def __init__(self, lm: dict, stock: dict, live=None):
        self.lm = lm          # "context\x1ftyped" -> {text: [log probability, space after]}
        self.stock = stock    # context -> {text: [...]}
        self.live = live
        self.live_requests = 0

    def reading_scores(self, context, readings, typed):
        texts = [r["text"] for r in readings]
        entry = self.lm.get(context + "\x1f" + typed)
        if entry is not None and all(t in entry for t in texts):
            return {t: tuple(entry[t]) for t in texts}
        if self.live is None:
            raise CacheMiss(f"model numbers for {typed!r} after {context[-40:]!r}")
        self.live_requests += 1
        found = self.live.scores(context, texts, typed)
        self.lm.setdefault(context + "\x1f" + typed, {}).update({t: list(v) for t, v in found.items()})
        return found

    def step_scores(self, context, texts, prompt):
        if prompt != "stock":
            raise SystemExit(f"the benchmark knows only the stock prompt of the apostrophe step, not {prompt!r}")
        entry = self.stock.get(context)
        if entry is not None and all(t in entry for t in texts):
            return {t: tuple(entry[t]) for t in texts}
        if self.live is None:
            raise CacheMiss(f"stock numbers after {context[-40:]!r}")
        self.live_requests += 1
        found = self.live.step_scores(context, texts, "stock")
        self.stock.setdefault(context, {}).update({t: list(v) for t, v in found.items()})
        return found


def drain_stderr(live, path: Path) -> None:
    """lm_score writes a line to stderr for many requests, and rerank.LanguageModel reads stderr
    only when it closes. A full pipe would stop lm_score, so a thread copies stderr to a file."""
    import threading

    def copy():
        with path.open("a", encoding="utf-8") as file:
            for line in live.process.stderr:
                file.write(line)
                file.flush()

    threading.Thread(target=copy, daemon=True).start()


# ---- Engine choice from readings ----

def emulate(entry: dict, previous_word: str, values: Values):
    """The readings that duo_english_readings would give with the personal values, rebuilt from
    the readings of the precompute (no table). Returns (list of reading dicts, cover misses).

    entry: "pool" [[text, score, slips, as_typed, chosen], ...] the whole pool with the
    apostrophe readings; "search" {text: score} the pool without them, so the readings that
    duo_correct_english compares; "known" bool; "typed" the text as typed."""
    pool = entry["pool"]
    if values.store is None:
        listed = entry["list"]
        return [dict(text=r[0], score=r[1], slips=r[2], as_typed=bool(r[3]), chosen=bool(r[4]),
                     words_known=entry["known"], personal=0.0) for r in listed], 0
    parts = {r[0]: values.reading_part(previous_word, r[0]) for r in pool}
    typed_text = entry["typed"]
    typed_score = next(r[1] for r in pool if r[3]) + parts[typed_text]
    margin = MARGIN_KNOWN if entry["known"] else MARGIN_UNKNOWN
    best, best_gain = typed_text, 0.0
    for text, score in entry["search"].items():
        gain = score + parts[text] - typed_score
        if gain >= margin and gain > best_gain:
            best, best_gain = text, gain
    items = [dict(text=r[0], score=r[1] + parts[r[0]], slips=r[2], as_typed=bool(r[3]), chosen=r[0] == best,
                  words_known=entry["known"], personal=parts[r[0]]) for r in pool]
    items.sort(key=lambda r: -r["score"])
    count = min(len(items), LIST_SIZE)
    listed = items[:count]
    for item in items[count:]:
        if not item["as_typed"] and not item["chosen"]:
            continue
        slot = count - 1
        while listed[slot]["as_typed"] or listed[slot]["chosen"]:
            slot -= 1
        listed[slot] = item
    covered = set(entry["cover"])
    kept = [r for r in listed if r["text"] in covered or r["as_typed"] or r["chosen"]]
    return kept, len(listed) - len(kept)


# ---- Back ends ----

class ReplayEngine:
    """Stage A: the readings of the precompute with the personal values added in Python."""

    def __init__(self, data: dict):
        self.engine = data["engine"]
        self.values = Values(None, data["lexicon"])
        self.cover_misses = 0
        self.engine_misses = 0

    def set_store(self, store):
        self.values = Values(store, self.values.lexicon)

    def readings(self, previous_word, typed, ends_with_space):
        entry = self.engine.get(f"{previous_word}\t{typed}\t{int(ends_with_space)}")
        if entry is None:
            self.engine_misses += 1
            raise CacheMiss(f"engine readings of {typed!r} after {previous_word!r}")
        if entry.get("none"):
            return None
        listed, misses = emulate(entry, previous_word, self.values)
        self.cover_misses += misses
        return listed


class LiveEngine:
    """Stage B: the real engine with the personal table set through personal_engine.py."""

    def __init__(self, lexicon: dict):
        from personal_engine import PersonalEngine, ENGLISH
        self.engine = PersonalEngine()
        self.language = ENGLISH
        self.values = Values(None, lexicon)
        self.cover_misses = 0
        self.engine_misses = 0

    def set_store(self, store):
        self.values = Values(store, self.values.lexicon)
        table = self.values.table()
        if table is None:
            self.engine.clear_table(self.language)
            return
        if self.values.store.settings.mode == personal_store.INTERPOLATE:
            raise SystemExit("stage B of this harness builds mode 1 tables only")
        self.engine.set(self.language, "personal_mode", 1)
        words, pairs = table
        if words:
            self.engine.set_table(self.language, words, pairs)
        else:
            self.engine.clear_table(self.language)

    def readings(self, previous_word, typed, ends_with_space):
        found = self.engine.english_readings(previous_word, typed, LIST_SIZE, ends_with_space)
        if found is None:
            return None
        known = self.engine.words_known(typed)
        return [dict(text=r.text, score=r.score, slips=r.slip_cost, as_typed=r.as_typed, chosen=r.chosen,
                     words_known=known, personal=r.personal) for r in found]

    def predicted(self, previous_word, prefix, weight):
        self.engine.set(self.language, "personal_prediction_weight", weight)
        return [w.text.lower() for w in self.engine.predict(previous_word, prefix, max(STRIP_SIZES))]


def strip_previous_word(context: str, token: Token, w: int) -> str:
    """The previous word that the strip gets for word w of a token: the last word of the intended
    text before the token when the word starts the token, otherwise "". The text before already
    ends in a space, which word_before_space needs."""
    if token.clean[:token.offsets[w]]:
        return ""
    return rerank.word_before_space(context + " ") if context else ""


def strip_keys(stream: list[dict]):
    """Yields (previous word, typed prefix) for every strip call of sim.simulate, in order. The
    calls depend only on the intended text, so they are the same for every setting."""
    post, context = None, ""
    for sentence in stream:
        if sentence["post"] != post:
            post, context = sentence["post"], ""
        tokens = tokens_of(sentence)
        if tokens is None:
            context = (context + " " + sentence["text"]).strip()
            continue
        for token in tokens:
            for w, (clean, typed) in enumerate(zip(token.clean_words, token.typed_words)):
                previous_word = strip_previous_word(context, token, w)
                for letters in STRIP_LETTERS:
                    if len(clean) > letters:
                        yield previous_word, typed[:letters].lower()
            context = context + (" " if context else "") + token.clean


def load_person(precompute: Path, strip_root: Path, corpus: str, split: str) -> dict:
    """The precompute of one person with the strip cache of build/personal-words/bench_en/strip
    (repair_strip.py) in place of the precompute's own strip cache, whose keys lack the previous
    word. Stops when the repaired file is missing."""
    data = json.loads(precompute.read_text(encoding="utf-8"))
    path = strip_root / corpus / split / f"{precompute.stem}.json"
    if not path.exists():
        raise SystemExit(f"no repaired strip file {path}: run repair_strip.py {corpus}/{split}")
    repaired = json.loads(path.read_text(encoding="utf-8"))
    if repaired["person"] != data["person"]:
        raise SystemExit(f"{path} is for person {repaired['person']}, not {data['person']}")
    for word, entry in repaired["lexicon"].items():
        if word in data["lexicon"] and data["lexicon"][word] != entry:
            raise SystemExit(f"{path}: lexicon entry of {word!r} differs from the precompute's")
        data["lexicon"][word] = entry
    data["predict"] = repaired["predict"]
    return data


def strip_from_cache(data: dict, values: Values, previous_word: str, prefix: str, weight: float):
    """The first words of duo_predict_english with the personal values, from the precompute's
    first PREDICTION_DEPTH words. Returns (texts, sure): sure is False when a word below the cut
    could still reach the first max(STRIP_SIZES) places."""
    listed = data["predict"].get(f"{previous_word}\t{prefix}")
    if listed is None:
        raise CacheMiss(f"predicted words of {prefix!r} after {previous_word!r}")
    size = max(STRIP_SIZES)
    if values.store is None:
        return [t.lower() for t, _ in listed[:size]], True
    def known(word):
        if word not in values.lexicon:
            raise SystemExit(f"strip word {word!r} is not in the lexicon map")
        return values.lexicon[word] is not None

    previous = previous_word if previous_word and known(previous_word) else None
    scored = []
    for text, value in listed:
        word = text.lower()
        change = values.change(previous, word) if known(word) else 0.0
        scored.append((value + weight * change, word))
    order = sorted(range(len(scored)), key=lambda i: -scored[i][0])
    texts = [scored[i][1] for i in order[:size]]
    sure = True
    if len(listed) >= PREDICTION_DEPTH and len(order) >= size:
        floor = listed[-1][1]
        threshold = scored[order[size - 1]][0]
        shown = {w for _, w in scored}
        best_hidden = 0.0
        for key in values.store.word_keys():
            word = key.split("\x1f", 1)[1]
            if word.startswith(prefix) and word not in shown and len(word) > len(prefix):
                if values.lexicon.get(word) is not None:
                    best_hidden = max(best_hidden, values.change(previous, word))
        sure = floor + weight * best_hidden < threshold
    return texts, sure


# ---- The chooser ----

@dataclass
class TokenState:
    forced_end: int | None = None   # calls that end at or before this offset read the token before
    two_word: bool = False
    discarded: bool = False
    lm_misses: int = 0


def make_chooser(model, personal_weight: float, state: TokenState, on_choice=None):
    def chooser(readings, text_before, typed):
        chosen = next(r for r in readings if r["chosen"])
        if state.forced_end is not None and len(text_before) + len(typed) <= state.forced_end:
            # The token before came out right in an earlier step of the simulation; its own read
            # is not part of this step. The text as typed keeps its length and word count, so the
            # two-word span and the document after it are the keyboard's.
            return next(r for r in readings if r["as_typed"])["text"]
        if state.forced_end is not None:
            if len(text_before) < state.forced_end:
                state.two_word = True
            elif not state.two_word:
                # A one-word read after the token before, which this case holds as typed. The
                # simulation types the token alone in its place (simulate), so this read is dropped.
                state.discarded = True
                return chosen["text"]
        context = text_before.rstrip(" ")
        if "|" in context:
            # The keyboard builds no prompt for a text with a bar, and keeps the engine's choice.
            return chosen["text"]
        if personal_weight:
            readings = [dict(r, score=r["score"] + personal_weight * r["personal"]) for r in readings]
        try:
            choice = rerank.choose(readings, context, RULE, model, typed)
        except CacheMiss:
            state.lm_misses += 1
            choice = chosen["text"]
        if on_choice is not None:
            on_choice(readings, context, typed, choice)
        return choice
    return chooser


# ---- One person ----

@dataclass
class WordResult:
    sentence: int
    clean: str
    typed: str
    final: str
    right: bool
    slipped: bool
    strip: dict = field(default_factory=dict)   # "k3j1": hit, ...


def evaluate(output: str, expected: list[str], previous_count: int, two_word: bool):
    """Final words of the current token, and which words of the token before went wrong."""
    found = LATIN_WORD.findall(output)
    current = expected[previous_count:]
    if len(found) == len(expected):
        finals = found[previous_count:]
        broken = [i for i in range(previous_count) if two_word and found[i].lower() != expected[i].lower()]
        return finals, broken
    if two_word:
        # The two-word read changed the count of words: every word of both tokens is wrong.
        return ["\x00"] * len(current), list(range(previous_count))
    if len(found) >= len(current) and current:
        return found[len(found) - len(current):], []
    return ["\x00"] * len(current), []


def run_case(case, engine, model, capitals, personal_weight, state, counters, log):
    chooser = make_chooser(model, personal_weight, state)
    try:
        return rerank.type_case(case, engine, chooser, capitals, keep_capitals=True)
    except CacheMiss as miss:
        counters["engine_misses"] += 1
        if log:
            log(f"engine miss: {miss}")
    except SystemExit as error:
        counters["type_errors"] += 1
        if log:
            log(f"type_case stopped on {case['typed']!r}: {error}")
    return case["typed"]


def simulate(stream: list[dict], engine, model, capitals, store, personal_weight: float,
             strip=None, prediction_weight: float = 1.0, log=None):
    """Types one person's stream. `engine` has readings() and set_store(); `strip(values,
    previous, prefix, weight)` gives (texts, sure). Returns (word results, counters)."""
    results: list[WordResult] = []
    counters = {"sentences": 0, "skipped_sentences": 0, "tokens": 0, "two_word_reads": 0, "lm_misses": 0,
                "engine_misses": 0, "type_errors": 0, "strip_unsure": 0}
    post, context = None, ""
    for index, sentence in enumerate(stream):
        if sentence["post"] != post:
            post, context = sentence["post"], ""
        engine.set_store(store)
        values = engine.values
        tokens = tokens_of(sentence)
        if tokens is None:
            counters["skipped_sentences"] += 1
            context = (context + " " + sentence["text"]).strip()
            continue
        counters["sentences"] += 1
        first = len(results)
        previous_right = False
        previous_context = None
        for t, token in enumerate(tokens):
            counters["tokens"] += 1
            before = cut_context(context)
            state = TokenState()
            expected = list(token.clean_words)
            previous_count = 0
            if t > 0 and previous_right:
                base = cut_context(previous_context)
                start = base + " " if base else ""
                state.forced_end = len(start) + len(tokens[t - 1].typed)
                case = {"context": base, "typed": tokens[t - 1].typed + " " + token.typed}
                expected = list(tokens[t - 1].clean_words) + expected
                previous_count = len(tokens[t - 1].clean_words)
            else:
                case = {"context": before, "typed": token.typed}
            output = run_case(case, engine, model, capitals, personal_weight, state, counters, log)
            if previous_count and not state.two_word:
                # No two-word read: the keyboard read the token alone, after the right token before.
                state = TokenState()
                expected = list(token.clean_words)
                previous_count = 0
                case = {"context": before, "typed": token.typed}
                output = run_case(case, engine, model, capitals, personal_weight, state, counters, log)
            counters["lm_misses"] += state.lm_misses
            counters["two_word_reads"] += int(state.two_word)
            finals, broken = evaluate(output, expected, previous_count, state.two_word)
            for i in broken:
                result = results[len(results) - previous_count + i]
                result.right = False
                result.final = "(changed by the two-word read)"
            token_right = True
            for w, (clean, typed) in enumerate(zip(token.clean_words, token.typed_words)):
                final = finals[w]
                right = final.lower() == clean.lower()
                token_right &= right
                result = WordResult(index, clean, typed, final, right, typed != clean)
                if strip is not None:
                    previous_word = strip_previous_word(context, token, w)
                    for letters in STRIP_LETTERS:
                        if len(clean) <= letters:
                            continue
                        prefix = typed[:letters].lower()
                        try:
                            texts, sure = strip(values, previous_word, prefix, prediction_weight)
                        except CacheMiss:
                            counters["engine_misses"] += 1
                            continue
                        counters["strip_unsure"] += int(not sure)
                        for size in STRIP_SIZES:
                            result.strip[f"k{size}j{letters}"] = clean.lower() in texts[:size]
                results.append(result)
            previous_right = token_right and not broken
            previous_context = context
            context = context + (" " if context else "") + token.clean
        if store is not None:
            previous = None
            for result in results[first:]:
                if result.right and not result.slipped:
                    increment = store.settings.typed_increment
                elif result.right:
                    increment = store.settings.corrected_increment
                else:
                    increment = store.settings.pick_increment
                key = personal_store.en_key(result.clean)
                store.commit([key], previous, increment)
                store.settle()
                previous = key
    return results, counters


# ---- Metrics ----

def metrics(results: list[WordResult], baseline: list[WordResult] | None = None) -> dict:
    words = len(results)
    wrong = sum(not r.right for r in results)
    typed_right = [r for r in results if not r.slipped]
    slipped = [r for r in results if r.slipped]
    seen_wrong: set[str] = set()
    repeat_den = repeat_wrong = 0
    for r in results:
        key = r.clean.lower()
        if key in seen_wrong:
            repeat_den += 1
            repeat_wrong += int(not r.right)
        if not r.right:
            seen_wrong.add(key)
    out = {
        "words": words, "wrong": wrong, "word_error_rate": wrong / words if words else None,
        "typed_right": len(typed_right), "false_corrections": sum(not r.right for r in typed_right),
        "false_correction_rate": (sum(not r.right for r in typed_right) / len(typed_right)) if typed_right else None,
        "slipped": len(slipped), "slips_fixed": sum(r.right for r in slipped),
        "slip_fix_rate": (sum(r.right for r in slipped) / len(slipped)) if slipped else None,
        "repeat_words": repeat_den, "repeat_wrong": repeat_wrong,
        "repeat_error_rate": repeat_wrong / repeat_den if repeat_den else None,
    }
    strip_keys = sorted({k for r in results for k in r.strip})
    if strip_keys:
        for key in strip_keys:
            cases = [r.strip[key] for r in results if key in r.strip]
            out[f"strip_{key}"] = sum(cases) / len(cases)
        keystrokes = sum(len(r.clean) + 1 for r in results)
        for size in STRIP_SIZES:
            saved = 0
            for r in results:
                for letters in STRIP_LETTERS:
                    if r.strip.get(f"k{size}j{letters}"):
                        saved += len(r.clean) - letters
                        break
            out[f"strip_saved_k{size}"] = saved / keystrokes
    if baseline is not None:
        if len(baseline) != words:
            raise SystemExit("the baseline has another count of words")
        out["harm"] = sum(b.right and not r.right for b, r in zip(baseline, results))
        out["gain"] = sum(r.right and not b.right for b, r in zip(baseline, results))
    return out


def pooled(per_person: list[dict]) -> dict:
    """Pooled rates from the counts of every person."""
    total = {k: sum(p[k] for p in per_person) for k in ("words", "wrong", "typed_right", "false_corrections",
                                                        "slipped", "slips_fixed", "repeat_words", "repeat_wrong")}
    out = dict(total)
    out["word_error_rate"] = total["wrong"] / total["words"]
    out["false_correction_rate"] = total["false_corrections"] / total["typed_right"]
    out["slip_fix_rate"] = total["slips_fixed"] / total["slipped"]
    out["repeat_error_rate"] = total["repeat_wrong"] / total["repeat_words"] if total["repeat_words"] else None
    for key in ("harm", "gain"):
        if all(key in p for p in per_person):
            out[key] = sum(p[key] for p in per_person)
    for key in ("strip_unsure", "cover_misses", "lm_misses", "engine_misses", "type_errors", "two_word_reads"):
        if all(key in p for p in per_person):
            out[key] = sum(p[key] for p in per_person)
    strip_keys = [k for k in per_person[0] if k.startswith("strip_k") or k.startswith("strip_saved")]
    for key in strip_keys:
        # Weighted by words: close enough for a first look; the per-person values are exact.
        out[key] = sum(p[key] * p["words"] for p in per_person) / total["words"]
    return out
