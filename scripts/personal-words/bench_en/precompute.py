"""Stage A precompute of the English benchmark: for every token of every person, the engine
readings without a personal table and the model numbers of those readings, for both ways the
simulation can type the token (alone, and in a two-word span after the token before), and the
predicted words of the strip.

One JSON file per person in build/personal-words/bench_en/precompute/<corpus>/<split>/. A person
whose file exists is skipped, so a rerun resumes. state.json beside the files lists the persons
done with their timing.

Usage, in WSL from the repository root (the README gives the detached launcher):
    LD_LIBRARY_PATH=<llama lib> python3 -u scripts/personal-words/bench_en/precompute.py \
        --lm <lm_score> --model <gguf> --threads 2 hn/dev hn/test
"""
from __future__ import annotations

import argparse
import json
import os
import time
from pathlib import Path

import sim
from sim import rerank


class RecordingEngine:
    """The engine without a table. Each call records the list of 8 that the keyboard reads, the
    whole pool with and without the apostrophe readings, and whether the typed words are known."""

    def __init__(self):
        from personal_engine import PersonalEngine, ENGLISH
        self.engine = PersonalEngine()
        self.language = ENGLISH
        self.data: dict = {}
        self.lexicon: dict = {}
        self.last_entry = None
        self.seconds = 0.0
        self.calls = 0
        self.list_mismatches = 0
        self.choice_mismatches = 0

    def note_word(self, word: str) -> None:
        word = word.lower()
        if word in self.lexicon:
            return
        number = self.engine.word_number(self.language, word, None) if word else None
        self.lexicon[word] = None if number is None else [number, self.engine.word_log_probability(self.language, number)]

    def readings(self, previous_word, typed, ends_with_space):
        key = f"{previous_word}\t{typed}\t{int(ends_with_space)}"
        if key in self.data:
            entry = self.data[key]
            self.last_entry = entry
            return None if entry.get("none") else self.listed(entry)
        started = time.monotonic()
        engine = self.engine
        listed = engine.english_readings(previous_word, typed, sim.LIST_SIZE, ends_with_space)
        if listed is None:
            self.data[key] = {"none": True}
            self.last_entry = self.data[key]
            self.seconds += time.monotonic() - started
            return None
        pool = engine.english_readings(previous_word, typed, sim.READING_POOL, ends_with_space)
        engine.set(self.language, "apostrophe_readings", 0)
        try:
            search = engine.english_readings(previous_word, typed, sim.READING_POOL, ends_with_space)
        finally:
            engine.set(self.language, "apostrophe_readings", 1)
        known = engine.words_known(typed)
        self.seconds += time.monotonic() - started
        self.calls += 1
        if previous_word:
            self.note_word(previous_word)
        for reading in pool:
            for word in reading.text.split(" "):
                self.note_word(word[:-1] if word.endswith(",") and len(word) > 1 else word)
        ordered = sorted(pool, key=lambda r: -r.score)
        cover = []
        for reading in ordered[:sim.LIST_SIZE + sim.LM_EXTRA] + list(listed):
            if reading.text not in cover:
                cover.append(reading.text)
        entry = {
            "typed": typed, "known": known,
            "list": [[r.text, r.score, r.slip_cost, int(r.as_typed), int(r.chosen)] for r in listed],
            "pool": [[r.text, r.score, r.slip_cost, int(r.as_typed), int(r.chosen)] for r in pool],
            "search": {r.text: r.score for r in search if not r.as_typed},
            "cover": cover,
        }
        # The rebuilt list of 8 with no values must be the engine's own list, chosen mark included.
        rebuilt, _ = sim.emulate(entry, previous_word, sim.Values(_Zero(), self.lexicon))
        if [r["text"] for r in rebuilt] != [r.text for r in listed]:
            self.list_mismatches += 1
            entry["list_mismatch"] = True
        if next(r["text"] for r in rebuilt if r["chosen"]) != next(r.text for r in listed if r.chosen):
            self.choice_mismatches += 1
            entry["choice_mismatch"] = True
        self.data[key] = entry
        self.last_entry = entry
        return self.listed(entry)

    @staticmethod
    def listed(entry):
        return [dict(text=r[0], score=r[1], slips=r[2], as_typed=bool(r[3]), chosen=bool(r[4]),
                     words_known=entry["known"], personal=0.0) for r in entry["list"]]


class _Zero:
    """A store that gives no values, so emulate() runs its own rebuild with every value 0."""

    class settings:
        mode = "count"

    def word_value(self, key, background):
        return None

    def pair_value(self, previous, word):
        return None


class RecordingModel(sim.CachedModel):
    """Model numbers for the whole cover of the last engine call: the readings the rule reads now,
    and the readings that the personal values could bring into the list later."""

    def __init__(self, live, engine: RecordingEngine):
        super().__init__({}, {}, live)
        self.engine = engine

    def reading_scores(self, context, readings, typed):
        key = context + "\x1f" + typed
        texts = [r["text"] for r in readings]
        entry = self.lm.get(key)
        if entry is None or not all(t in entry for t in texts):
            cover = list(dict.fromkeys(texts + list(self.engine.last_entry.get("cover", []))))
            found = self.live.scores(context, cover, typed)
            self.lm.setdefault(key, {}).update({t: list(v) for t, v in found.items()})
            entry = self.lm[key]
            # The apostrophe step reads the stock prompt when the list holds a twin of the typed
            # text. With personal values a twin of the cover can enter the list, so the stock
            # numbers of the whole cover are read whenever the cover holds a twin.
            typed_text = next((r["text"] for r in readings if r["as_typed"]), typed)
            if any(rerank.is_twin(t, typed_text, sim.RULE.apostrophe_scope) for t in cover):
                self.step_scores(context, cover, "stock")
        return {t: tuple(entry[t]) for t in texts}

    def step_scores(self, context, texts, prompt):
        if prompt != "stock":
            raise SystemExit(f"unknown prompt {prompt!r}")
        entry = self.stock.get(context)
        if entry is None or not all(t in entry for t in texts):
            cover = list(dict.fromkeys(list(texts) + list(self.engine.last_entry.get("cover", []))))
            found = self.live.step_scores(context, cover, "stock")
            self.stock.setdefault(context, {}).update({t: list(v) for t, v in found.items()})
            entry = self.stock[context]
        return {t: tuple(entry[t]) for t in texts}


def run_case(case, engine, model, capitals, state):
    chooser = sim.make_chooser(model, 0.0, state)
    try:
        rerank.type_case(case, engine, chooser, capitals, keep_capitals=True)
        return None
    except SystemExit as error:
        return f"type_case stopped on {case['typed']!r}: {error}"


def precompute_person(path: Path, out: Path, live, capitals, log, sentences: int | None = None) -> dict:
    stream = sim.load_stream(path)[:sentences]
    engine = RecordingEngine()
    model = RecordingModel(live, engine)
    predict: dict = {}
    errors: list[str] = []
    started = time.monotonic()
    lm_before_seconds, lm_before_requests = live.seconds, live.requests
    predict_seconds = 0.0
    words = tokens_total = skipped = 0
    post, context = None, ""
    for index, sentence in enumerate(stream):
        if sentence["post"] != post:
            post, context = sentence["post"], ""
        tokens = sim.tokens_of(sentence)
        if tokens is None:
            skipped += 1
            context = (context + " " + sentence["text"]).strip()
            continue
        previous_context = None
        for t, token in enumerate(tokens):
            tokens_total += 1
            for word in token.clean_words:
                engine.note_word(word)
            # The token alone after the intended text.
            error = run_case({"context": sim.cut_context(context), "typed": token.typed}, engine, model,
                             capitals, sim.TokenState())
            if error:
                errors.append(error)
            # The two-word way: after the token before, which came out right.
            if t > 0:
                base = sim.cut_context(previous_context)
                start = base + " " if base else ""
                state = sim.TokenState(forced_end=len(start) + len(tokens[t - 1].typed))
                error = run_case({"context": base, "typed": tokens[t - 1].typed + " " + token.typed}, engine, model,
                                 capitals, state)
                if error:
                    errors.append(error)
            # The strip.
            moment = time.monotonic()
            for w, (clean, typed) in enumerate(zip(token.clean_words, token.typed_words)):
                words += 1
                previous_word = sim.strip_previous_word(context, token, w)
                for letters in sim.STRIP_LETTERS:
                    if len(clean) <= letters:
                        continue
                    prefix = typed[:letters].lower()
                    key = f"{previous_word}\t{prefix}"
                    if key not in predict:
                        listed = engine.engine.predict(previous_word, prefix, sim.PREDICTION_DEPTH)
                        predict[key] = [[p.text, p.value] for p in listed]
                        for p in listed:
                            engine.note_word(p.text)
                    if previous_word:
                        engine.note_word(previous_word)
            predict_seconds += time.monotonic() - moment
            previous_context = context
            context = context + (" " if context else "") + token.clean
        if index % 50 == 0:
            log(f"{path.stem}: sentence {index + 1}/{len(stream)}, {words} words, "
                f"{time.monotonic() - started:.0f} s, model {live.requests - lm_before_requests} requests")
    seconds = time.monotonic() - started
    timing = {
        "words": words, "tokens": tokens_total, "skipped_sentences": skipped, "seconds": seconds,
        "engine_calls": engine.calls, "engine_seconds": engine.seconds,
        "model_requests": live.requests - lm_before_requests, "model_seconds": live.seconds - lm_before_seconds,
        "predict_seconds": predict_seconds, "list_mismatches": engine.list_mismatches,
        "choice_mismatches": engine.choice_mismatches, "type_errors": len(errors),
    }
    data = {"person": path.stem, "engine": engine.data, "lm": model.lm, "stock": model.stock, "predict": predict,
            "lexicon": engine.lexicon, "errors": errors, "timing": timing}
    temporary = out.with_suffix(".tmp")
    temporary.write_text(json.dumps(data), encoding="utf-8")
    os.replace(temporary, out)
    return timing


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--lm", type=Path, required=True)
    parser.add_argument("--model", type=Path, required=True)
    parser.add_argument("--threads", type=int, required=True)
    parser.add_argument("--limit", type=int, help="persons per split, for a quick check")
    parser.add_argument("--sentences", type=int, help="first sentences per person, for a quick check")
    parser.add_argument("--out", type=Path, default=sim.OUT / "precompute")
    parser.add_argument("parts", nargs="+", help="corpus/split, as hn/dev")
    parser.add_argument("--shard", default="0/1", help="i/n: run only every n-th person of each split, from i")
    arguments = parser.parse_args()
    live = rerank.LanguageModel(arguments.lm, arguments.model, arguments.threads, no_context=False,
                                prompt_format=sim.PROMPT_FORMAT)
    capitals = rerank.PreferredCapitals(rerank.CAPITALS_TABLE)
    arguments.out.mkdir(parents=True, exist_ok=True)
    sim.drain_stderr(live, arguments.out / f"lm_score.{'_'.join(p.replace('/', '-') for p in arguments.parts)}.err")

    def log(message):
        print(time.strftime("%H:%M:%S"), message, flush=True)

    log(f"lm_score {live.ready}")
    for part in arguments.parts:
        corpus, split = part.split("/")
        folder = arguments.out / corpus / split
        folder.mkdir(parents=True, exist_ok=True)
        shard, shards = (int(x) for x in arguments.shard.split("/"))
        if not 0 <= shard < shards:
            raise SystemExit(f"bad --shard {arguments.shard}")
        state_path = folder / ("state.json" if shards == 1 else f"state.{shard}of{shards}.json")
        state = json.loads(state_path.read_text()) if state_path.exists() else {}
        paths = sim.persons(corpus, split)[:arguments.limit][shard::shards]
        for path in paths:
            out = folder / f"{path.stem}.json"
            if out.exists():
                log(f"{part} {path.stem}: done before")
                continue
            log(f"{part} {path.stem}: start")
            timing = precompute_person(path, out, live, capitals, log, arguments.sentences)
            state[path.stem] = timing
            state_path.write_text(json.dumps(state, indent=1))
            log(f"{part} {path.stem}: {json.dumps(timing)}")
    log("all parts done")
    log(live.close())


if __name__ == "__main__":
    main()
