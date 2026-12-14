"""Stage B: the real engine with the personal table set (README.md, "Stage B").

For each unit the engine gets the table built from the store (personal_engine.py), and the keyboard's
own calls run: duo_pinyin_readings_after (8 readings, 4 per end) and duo_convert_pinyin_after, with
the previous word when the setting has use_previous. Model numbers come from the stage A records
when the same reading exists there, and from a live zh_predict_cli call otherwise. With --compare,
the script also runs stage A on the same units and reports how often the two agree.

Run in WSL:
    nice -n 19 python3 -u stage_b.py SETTINGS.json --corpus zhihu --split dev --person ID \
        --settings-names baseline,mdi-g1-mu100 [--units 1500] [--compare] [--threads 3]
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

from common import CONVERT_CAPACITY, KEYBOARD_PER_END, KEYBOARD_READINGS, OUT, Model, Tokenizer, read_units, walk
from personal_engine import NO_WORD, PINYIN, PersonalEngine
from replay import load_person, run_person as replay_person, unit_words
from simulate import OldMemory, Personal, PersonResult, learn_unit, model_choice, read_settings, summarize, type_unit
import store as store_module


class LiveModel:
    """Model numbers from the stage A records, else from zh_predict_cli."""

    def __init__(self, records: list[dict], threads: int) -> None:
        self.cache = {}
        for record in records:
            for step in record["s"]:
                for reading in step["r"]:
                    if reading[4] is not None:
                        self.cache[(record["i"], step["k"], reading[0])] = reading[4]
        self.tokenizer = Tokenizer()
        self.threads = threads
        self.model = None
        self.hits = self.misses = 0
        self.seconds = 0.0

    def numbers(self, index: int, offset: int, context: str, texts: list[str]) -> list[float]:
        missing = [t for t in texts if (index, offset, t) not in self.cache]
        self.hits += len(texts) - len(missing)
        if missing:
            self.misses += len(missing)
            if self.model is None:
                self.model = Model(self.threads)
            started = time.perf_counter()
            got = self.model.score(self.tokenizer.encode(context), [self.tokenizer.encode(t) for t in missing])
            self.seconds += time.perf_counter() - started
            for t, n in zip(missing, got):
                self.cache[(index, offset, t)] = n
        return [self.cache[(index, offset, t)] for t in texts]


def run_person(setting, engine: PersonalEngine, records: list[dict], contexts: list[str], word_lp: dict,
               live: LiveModel, timing: dict) -> PersonResult:
    if setting.pairs_across_units != setting.use_previous:
        # The engine forms the pair of the previous word only when it reads after that word.
        raise ValueError(f"setting {setting.name}: stage B needs pairs_across_units equal to use_previous")
    old = OldMemory() if setting.old_memory else None
    personal = Personal(setting) if setting.store is not None else None
    if personal is not None:
        personal.word_lp = word_lp
        mode = 2 if setting.store.mode == store_module.INTERPOLATE else 1
        engine.set(PINYIN, "personal_mode", mode)
        engine.set(PINYIN, "personal_lambda", setting.store.lambda_)
        engine.set(PINYIN, "personal_beta", setting.store.beta)
    engine.clear_table(PINYIN)
    table_version = -1
    result = PersonResult()
    seen: dict[str, int] = {}
    fixed: set = set()
    last_word: dict[int, int | None] = {}
    for record, context in zip(records, contexts):
        if personal is not None and personal.version != table_version:
            started = time.perf_counter()
            words, pairs = personal.engine_table()
            if words:
                engine.set_table(PINYIN, words, pairs)
            else:
                engine.clear_table(PINYIN)
            table_version = personal.version
            timing["table"] += time.perf_counter() - started
        previous_unit = last_word.get(record["prev"]) if record["prev"] is not None else None
        state = {"previous": previous_unit if setting.use_previous and previous_unit is not None else NO_WORD}
        letters, text = record["letters"], record["text"]

        def step_at(offset, rest_letters, record=record, context=context, state=state):
            started = time.perf_counter()
            previous = state["previous"]
            readings = engine.pinyin_readings(rest_letters, previous=previous, count=KEYBOARD_READINGS,
                                              keep_per_end=KEYBOARD_PER_END)
            convert = engine.convert_pinyin(rest_letters, previous=previous, capacity=CONVERT_CAPACITY)
            timing["engine"] += time.perf_counter() - started
            if not readings:
                return [(c.text, c.consumed) for c in convert[1:]], None
            scores = [r.score for r in readings]
            parts = [r.personal for r in readings]
            if len(readings) >= 2:
                numbers = live.numbers(record["i"], offset, context + text[:offset], [r.text for r in readings])
            else:
                numbers = [None]
            lead = model_choice(scores, numbers, parts, setting.personal_weight)
            order = [lead] + [i for i in range(len(readings)) if i != lead]
            candidates = [(readings[i].text, readings[i].consumed) for i in order] + \
                         [(c.text, c.consumed) for c in convert[1:]]
            return candidates, readings[lead].text

        unit = type_unit_with_previous(letters, text, record["syllables"], step_at, old, engine, state,
                                       setting.use_previous)
        seen[letters] = seen.get(letters, 0) + 1
        result.units.append(unit)
        result.letters.append(letters)
        result.occurrence.append(seen[letters])
        result.fixed_before.append(letters in fixed)
        if not unit.first_right:
            fixed.add(letters)
        words = unit_words(record)
        last_word[record["i"]] = words[-1][0] if words else None
        if personal is not None and words:
            learn_unit(personal, setting, words, previous_unit, unit, text)
    engine.clear_table(PINYIN)
    return result


def type_unit_with_previous(letters, text, syllables, step_at, old, engine, state, use_previous):
    """type_unit, and with use_previous the previous word of a later step is the last lexicon word
    of the text committed before it in the unit."""
    if not use_previous:
        return type_unit(letters, text, syllables, step_at, old)
    from common import syllable_ends
    ends = syllable_ends(syllables)

    def step_with_previous(offset, rest_letters):
        if offset > 0:
            seg = engine.segment(letters[:ends[offset]], text[:offset])
            state["previous"] = seg[-1][0] if seg else NO_WORD
        return step_at(offset, rest_letters)

    return type_unit(letters, text, syllables, step_with_previous, old)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("settings")
    parser.add_argument("--corpus", required=True)
    parser.add_argument("--split", required=True)
    parser.add_argument("--person", required=True)
    parser.add_argument("--settings-names", required=True)
    parser.add_argument("--units", type=int, default=0, help="only the first N units (0: all)")
    parser.add_argument("--threads", type=int, default=3)
    parser.add_argument("--compare", action="store_true")
    parser.add_argument("--out", default="stage_b")
    args = parser.parse_args()
    with open(args.settings, encoding="utf-8") as handle:
        settings, baseline_name = read_settings(json.load(handle))
    wanted = args.settings_names.split(",")
    by_name = {s.name: s for s in settings}
    records, units, word_lp = load_person(args.corpus, args.split, args.person, partial=True)
    if args.units:
        records, units = records[:args.units], units[:args.units]
    contexts = [context for _, _, context, _ in units]
    engine = PersonalEngine(english_supplement=False, word_table=False)
    live = LiveModel(records, args.threads)
    report = {"person": f"{args.corpus}/{args.split}/{args.person}", "units": len(records), "settings": {}}
    for name in wanted:
        setting = by_name[name]
        timing = {"engine": 0.0, "table": 0.0}
        live.seconds = 0.0
        hits, misses = live.hits, live.misses
        started = time.perf_counter()
        b = run_person(setting, engine, records, contexts, word_lp, live, timing)
        seconds = time.perf_counter() - started
        entry = {"stage_b": summarize([b], None),
                 "ms_per_unit": seconds / len(records) * 1000,
                 "engine_ms_per_unit": timing["engine"] / len(records) * 1000,
                 "table_ms_per_unit": timing["table"] / len(records) * 1000,
                 "model_ms_per_unit": live.seconds / len(records) * 1000,
                 "model_numbers_cached": live.hits - hits, "model_numbers_live": live.misses - misses}
        if args.compare:
            a = replay_person(setting, records, word_lp)
            same_first = sum(x.first == y.first for x, y in zip(a.units, b.units))
            same_right = sum(x.first_right == y.first_right for x, y in zip(a.units, b.units))
            same_picks = sum(x.picks == y.picks for x, y in zip(a.units, b.units))
            entry["stage_a"] = summarize([a], None)
            entry["agreement"] = {"same_first_candidate": same_first / len(records),
                                  "same_first_right": same_right / len(records),
                                  "same_picks": same_picks / len(records),
                                  "a_right_b_wrong": sum(x.first_right and not y.first_right for x, y in zip(a.units, b.units)),
                                  "a_wrong_b_right": sum(y.first_right and not x.first_right for x, y in zip(a.units, b.units))}
        report["settings"][name] = entry
        print(name, json.dumps({k: v for k, v in entry.items() if k not in ("stage_a", "stage_b")}), flush=True)
        print("  B:", json.dumps({k: entry["stage_b"][k] for k in ("first_accuracy", "picks_per_unit", "char_accuracy")}),
              flush=True)
        if args.compare:
            print("  A:", json.dumps({k: entry["stage_a"][k] for k in ("first_accuracy", "picks_per_unit", "char_accuracy")}),
                  flush=True)
    if live.model is not None:
        live.model.close()
    out_dir = OUT / "results"
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / f"{args.out}.json").write_text(json.dumps(report, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
