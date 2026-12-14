"""Stage A precompute of the Chinese benchmark (README.md, "Stage A").

For each Chinese unit of each person, with no personal table:
- step 0, all the letters: the deep reading list (duo_pinyin_readings, 32 readings, 16 per end),
  each reading's engine score e, covered letters, lexicon words (duo_pinyin_segment of the
  letters and the reading's text) and the model number l (zh_predict_cli, the keyboard's context
  rule); and the single words of duo_convert_pinyin.
- the pick chain: while the rest of the intended text is not among the keyboard's 8 readings of
  the base order, the step after the longest right start among the single words, with the
  keyboard's own reading list (8 readings, 4 per end) and the same fields.

Writes build/personal-words/bench_zh/pre/<corpus>/<split>/<person>.jsonl, one line per unit, and
state.json beside it. A rerun resumes after the last complete line.

Run in WSL (run_precompute.sh starts it detached):
    nice -n 19 python3 -u precompute.py --corpora zhihu,v2ex --splits dev,test --threads 3
"""
from __future__ import annotations

import argparse
import json
import os
import time

from common import (CONVERT_CAPACITY, DEEP_PER_END, DEEP_READINGS, KEYBOARD_PER_END, KEYBOARD_READINGS, OUT,
                    Model, Tokenizer, persons, read_units, right_start, syllable_ends, walk)
from personal_engine import PINYIN, PersonalEngine

INTENDED_VALUE = 30.0


def base_top(readings: list, count: int = KEYBOARD_READINGS, per_end: int = KEYBOARD_PER_END) -> list[int]:
    """Indices of the readings that the keyboard's call (8 readings, 4 per end) would give, from a
    deeper list in engine order: at most `per_end` readings per last lexicon word."""
    kept: list[int] = []
    per: dict = {}
    for index, reading in enumerate(readings):
        end = reading[3][-1][0] if reading[3] else ("none", index)
        if per.get(end, 0) >= per_end:
            continue
        per[end] = per.get(end, 0) + 1
        kept.append(index)
        if len(kept) == count:
            break
    return kept


class Precompute:
    def __init__(self, threads: int) -> None:
        self.engine = PersonalEngine(english_supplement=False, word_table=False)
        self.tokenizer = Tokenizer()
        self.model = Model(threads)

    def step(self, letters: str, deep: bool) -> dict:
        engine = self.engine
        if deep:
            found = engine.pinyin_readings(letters, count=DEEP_READINGS, keep_per_end=DEEP_PER_END)
        else:
            found = engine.pinyin_readings(letters, count=KEYBOARD_READINGS, keep_per_end=KEYBOARD_PER_END)
        readings = []
        for r in found:
            seg = engine.segment(letters[:r.consumed], r.text) if r.consumed > 0 else None
            readings.append([r.text, r.score, r.consumed, [list(x) for x in seg] if seg else None, None])
        convert = engine.convert_pinyin(letters, capacity=CONVERT_CAPACITY)
        if found and convert and convert[0].text != found[0].text:
            raise AssertionError(f"convert and readings disagree on {letters}")
        return {"r": readings, "c": [[c.text, c.consumed] for c in convert[1:]]}

    def intended_reading(self, letters: str, text: str, seg) -> list | None:
        """The intended text as one more reading, when the deep list lacks it: the engine reads the
        letters with a table that gives each word of the intended cover a value of INTENDED_VALUE,
        and the engine score of that reading less its personal part is its score along that cover
        with no table. The replay lets this reading compete only when its personal part is above 0,
        because the engine with a table finds such a reading (stage B), and without one it does not."""
        numbers = sorted({n for n, _ in seg})
        self.engine.set(PINYIN, "personal_mode", 1)
        self.engine.set_table(PINYIN, {n: INTENDED_VALUE for n in numbers}, {})
        try:
            found = self.engine.pinyin_readings(letters, count=KEYBOARD_READINGS, keep_per_end=KEYBOARD_PER_END)
        finally:
            self.engine.clear_table(PINYIN)
        for r in found:
            if r.text == text and r.consumed == len(letters):
                return [r.text, r.score - r.personal, r.consumed, [list(x) for x in seg], None]
        return None

    def unit(self, unit: dict) -> tuple[dict, list]:
        """Engine work of one unit. Returns the record and the model requests (step, context offset)."""
        letters, text = unit["letters"], unit["text"]
        ends = syllable_ends(unit["syllables"])
        if ends[-1] != len(letters) or len(unit["syllables"]) != len(text):
            raise AssertionError(f"syllables do not fit {text} {letters}")
        seg = self.engine.segment(letters, text)
        steps = []
        offset_chars = 0
        while True:
            rest_letters = letters[ends[offset_chars]:]
            rest_text = text[offset_chars:]
            step = self.step(rest_letters, deep=not steps)
            step["k"] = offset_chars
            if not steps and seg and all(r[0] != text for r in step["r"]):
                extra = self.intended_reading(letters, text, seg)
                if extra is not None:
                    step["x"] = len(step["r"])
                    step["r"].append(extra)
            steps.append(step)
            readings = step["r"]
            # The extra intended reading is not in the keyboard's list without a table.
            plain = readings[:step["x"]] if "x" in step else readings
            top = base_top(plain) if len(steps) == 1 else list(range(len(readings)))
            if any(readings[i][0] == rest_text and readings[i][2] == len(rest_letters) for i in top):
                break
            rest_ends = [e - ends[offset_chars] for e in ends[offset_chars:]]
            best = 0
            for word, consumed in step["c"]:
                best = max(best, right_start(word, consumed, rest_text, rest_ends))
            if best == 0 or best >= len(rest_text):
                break
            offset_chars += best
        record = {"letters": letters, "text": text, "seg": [list(x) for x in seg] if seg else None, "s": steps}
        return record

    def words(self, record: dict, seen: set) -> dict:
        numbers = set()
        if record["seg"]:
            numbers.update(n for n, _ in record["seg"])
        for step in record["s"]:
            for reading in step["r"]:
                if reading[3]:
                    numbers.update(n for n, _ in reading[3])
        fresh = {}
        for number in sorted(numbers - seen):
            fresh[str(number)] = self.engine.word_log_probability(PINYIN, number)
            seen.add(number)
        return fresh

    def send(self, record: dict, context: str) -> list[int]:
        """Sends the model requests of a record; returns the request count per step."""
        counts = []
        for step in record["s"]:
            readings = step["r"]
            if len(readings) < 2:
                counts.append(0)  # the keyboard asks the model only for 2 readings or more
                continue
            ctx = self.tokenizer.encode(context + record["text"][:step["k"]])
            counts.append(self.model.send(ctx, [self.tokenizer.encode(r[0]) for r in readings]))
        return counts

    def receive(self, record: dict, counts: list[int]) -> None:
        for step, count in zip(record["s"], counts):
            if count == 0:
                continue
            numbers = self.model.receive(count)
            if len(numbers) != len(step["r"]):
                raise AssertionError("model numbers do not match the readings")
            for reading, number in zip(step["r"], numbers):
                reading[4] = number


def load_done(path) -> tuple[int, set]:
    """Count of complete records and the word numbers already written. Cuts a broken last line."""
    if not path.exists():
        return 0, set()
    good = []
    seen: set = set()
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            if not line.endswith("\n"):
                break
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                break
            good.append(line)
            seen.update(int(n) for n in record["w"])
    with open(path, encoding="utf-8") as handle:
        whole = handle.read()
    if whole != "".join(good):
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("".join(good))
    return len(good), seen


def run_person(pre: Precompute, corpus: str, split: str, person: str, state: dict, state_path) -> None:
    out_dir = OUT / "pre" / corpus / split
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{person}.jsonl"
    done, seen = load_done(path)
    units = list(walk(read_units(corpus, split, person)))
    key = f"{corpus}/{split}/{person}"
    entry = state.setdefault(key, {"units": len(units), "done": 0, "seconds": 0.0, "engine_seconds": 0.0,
                                   "model_wait_seconds": 0.0, "steps": 0, "requests": 0})
    if done >= len(units):
        entry["done"] = done
        return
    started = time.perf_counter()
    engine_seconds = model_wait = 0.0
    steps = requests = 0
    with open(path, "a", encoding="utf-8") as handle:
        pending = None
        for position in range(done, len(units) + 1):
            current = None
            if position < len(units):
                index, unit, context, previous = units[position]
                t = time.perf_counter()
                record = pre.unit(unit)
                record = {"i": index, "prev": previous, **record}
                record["w"] = pre.words(record, seen)
                engine_seconds += time.perf_counter() - t
                counts = pre.send(record, context)
                current = (record, counts)
            if pending is not None:
                t = time.perf_counter()
                pre.receive(*pending)
                model_wait += time.perf_counter() - t
                record_done = pending[0]
                handle.write(json.dumps(record_done, ensure_ascii=False, separators=(",", ":")) + "\n")
                handle.flush()
                steps += len(record_done["s"])
                requests += sum(pending[1])
                written = position - done
                if written % 200 == 0:
                    entry.update(done=done + written)
                    entry["seconds"] += time.perf_counter() - started
                    entry["engine_seconds"] += engine_seconds
                    entry["model_wait_seconds"] += model_wait
                    entry["steps"] += steps
                    entry["requests"] += requests
                    started = time.perf_counter()
                    engine_seconds = model_wait = 0.0
                    steps = requests = 0
                    save_state(state, state_path)
                    print(f"{key} {done + written}/{len(units)}", flush=True)
            pending = current
    entry["done"] = len(units)
    entry["seconds"] += time.perf_counter() - started
    entry["engine_seconds"] += engine_seconds
    entry["model_wait_seconds"] += model_wait
    entry["steps"] += steps
    entry["requests"] += requests
    save_state(state, state_path)
    print(f"{key} finished", flush=True)


def save_state(state: dict, path) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--corpora", default="zhihu,v2ex")
    parser.add_argument("--splits", default="dev,test")
    parser.add_argument("--threads", type=int, default=3)
    parser.add_argument("--persons", default="", help="comma list of person ids to limit the run")
    parser.add_argument("--shard", default="0/1", help="i/n: run only every n-th person of the order, from i")
    args = parser.parse_args()
    corpora = args.corpora.split(",")
    only = set(filter(None, args.persons.split(",")))
    shard, shards = (int(x) for x in args.shard.split("/"))
    if not 0 <= shard < shards:
        raise SystemExit(f"bad --shard {args.shard}")
    state_path = OUT / "pre" / ("state.json" if shards == 1 else f"state.{shard}of{shards}.json")
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state = json.loads(state_path.read_text(encoding="utf-8")) if state_path.exists() else {}
    pre = Precompute(args.threads)
    for split in args.splits.split(","):
        # Persons of the corpora in turn, so both corpora have finished persons early.
        lists = [[(c, p) for p in persons(c, split) if not only or p in only] for c in corpora]
        order = [item for group in zip(*lists) for item in group]
        longest = max(len(x) for x in lists)
        for group in lists:
            order += [item for item in group[min(len(x) for x in lists):longest] if item not in order]
        for corpus, person in order[shard::shards]:
            run_person(pre, corpus, split, person, state, state_path)
    pre.model.close()
    print("all finished", flush=True)


if __name__ == "__main__":
    main()
