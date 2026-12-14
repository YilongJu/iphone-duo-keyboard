"""Cover misses of the English stage A replay (scripts/personal-words/bench_en/README.md, "What stage
A emulates"): a reading that the personal values lift from below the precompute's cover (the
first 12 of the pool by score, plus the list of 8) into the list of 8. sim.emulate drops it.

For every setting of a settings file and every finished person, the script replays the person
and records, per token, the dropped readings. It reports:
  - calls: engine calls with at least one dropped reading, and dropped readings in all (the
    sweep's `cover_misses` counts the dropped readings and divides by words);
  - words in a token with a dropped reading, as a share of all words;
  - right_lost: a dropped reading spells the intended words, and the final word is wrong. The
    store might have fixed the word, so the replay counts against the store here;
  - wrong_kept: every dropped reading is wrong, and the final word is right. The store might have
    broken the word, so the replay counts for the store here;
  - the rank of each dropped reading in the pool without values, and the share of dropped
    readings that a cover of the first N would hold.

With --live, the replay keeps every reading of the list of 8 and asks lm_score for the model
numbers the precompute lacks. Its word error rate is the stage A number without the cover cut.

Usage, in WSL from scripts/personal-words/bench_en, after `source <(tr -d '\\r' < env.sh)`:
    nice -n 19 python3 ../cover-analysis/cover.py --settings settings/pilot.jsonl hn/dev blogs/dev
    nice -n 19 python3 ../cover-analysis/cover.py --settings settings/pilot.jsonl --only "count g1 k1" \
        --live --lm "$LM_SCORE" --model "$LM_MODEL" --threads 2 hn/dev blogs/dev
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bench_en"))
import sim  # noqa: E402
from sim import rerank, personal_store  # noqa: E402
from replay import load_settings  # noqa: E402

CUTS = (12, 16, 20, 24, 32, 48, 64)


class ProbeEngine(sim.ReplayEngine):
    def __init__(self, data, keep_all: bool):
        super().__init__(data)
        self.keep_all = keep_all
        self.pending: list[dict] = []

    def readings(self, previous_word, typed, ends_with_space):
        entry = self.engine.get(f"{previous_word}\t{typed}\t{int(ends_with_space)}")
        if entry is None or entry.get("none") or self.values.store is None:
            return super().readings(previous_word, typed, ends_with_space)
        full_entry = dict(entry, cover=[r[0] for r in entry["pool"]])
        full, _ = sim.emulate(full_entry, previous_word, self.values)
        kept, misses = sim.emulate(entry, previous_word, self.values)
        if misses:
            covered = set(entry["cover"])
            order = [r[0] for r in sorted(entry["pool"], key=lambda r: -r[1])]
            dropped = [r["text"] for r in full if r["text"] not in covered and not r["as_typed"] and not r["chosen"]]
            self.pending.append({"typed": typed, "dropped": dropped, "ranks": [order.index(t) for t in dropped]})
        self.cover_misses += misses
        return full if self.keep_all else kept


def run(data, stream, setting, capitals, keep_all, live):
    engine = ProbeEngine(data, keep_all)
    model = sim.CachedModel(data["lm"], data["stock"], live)
    store = personal_store.PersonalWords(sim.store_settings(setting["store"])) if setting.get("store") else None
    tokens = []
    original = sim.evaluate

    def evaluate(output, expected, previous_count, two_word):
        tokens.append({"expected": [w.lower() for w in expected], "current": len(expected) - previous_count,
                       "calls": engine.pending})
        engine.pending = []
        return original(output, expected, previous_count, two_word)

    sim.evaluate = evaluate
    try:
        results, counters = sim.simulate(stream, engine, model, capitals, store, setting.get("personal_weight", 0.0))
    finally:
        sim.evaluate = original
    counters["cover_misses"] = engine.cover_misses
    counters["live_requests"] = model.live_requests
    return results, counters, tokens


def classify(results, tokens):
    out = {"words": len(results), "calls": 0, "dropped": 0, "words_in_token_with_drop": 0,
           "right_lost": 0, "wrong_kept": 0, "ranks": []}
    cursor = 0
    for token in tokens:
        words = results[cursor:cursor + token["current"]]
        cursor += token["current"]
        if not token["calls"]:
            continue
        out["calls"] += len(token["calls"])
        out["words_in_token_with_drop"] += len(words)
        right_dropped = False
        for call in token["calls"]:
            out["dropped"] += len(call["dropped"])
            out["ranks"] += call["ranks"]
            for text in call["dropped"]:
                found = [w.lower() for w in sim.LATIN_WORD.findall(text)]
                if found and len(found) <= len(token["expected"]) and found == token["expected"][-len(found):] \
                        and len(found) >= token["current"]:
                    right_dropped = True
        token_right = all(w.right for w in words)
        if right_dropped and not token_right:
            out["right_lost"] += len(words)
        if not right_dropped and token_right:
            out["wrong_kept"] += len(words)
    if cursor != len(results):
        raise SystemExit(f"token walk covers {cursor} words of {len(results)}")
    return out


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--settings", type=Path, required=True)
    parser.add_argument("--only", action="append", help="setting names to run (default all)")
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--lm", type=Path)
    parser.add_argument("--model", type=Path)
    parser.add_argument("--threads", type=int, default=2)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("parts", nargs="+")
    args = parser.parse_args()
    settings = load_settings(args.settings)
    if args.only:
        missing = set(args.only) - {s["name"] for s in settings}
        if missing:
            raise SystemExit(f"unknown settings {sorted(missing)}")
        settings = [s for s in settings if s["name"] in args.only or s["name"] == "baseline"]
    live = None
    if args.live:
        live = rerank.LanguageModel(args.lm, args.model, args.threads, no_context=False,
                                    prompt_format=sim.PROMPT_FORMAT)
        sim.drain_stderr(live, args.out.with_suffix(".lm_score.err"))
    capitals = rerank.PreferredCapitals(rerank.CAPITALS_TABLE)
    report = {}
    for part in args.parts:
        corpus, split = part.split("/")
        folder = sim.OUT / "precompute" / corpus / split
        for path in sorted(p for p in folder.glob("*.json") if not p.name.startswith("state")):
            data = json.loads(path.read_text(encoding="utf-8"))
            stream = sim.load_stream(sim.STREAMS / corpus / split / f"{path.stem}.jsonl")
            baseline = None
            for setting in settings:
                results, counters, tokens = run(data, stream, setting, capitals, False, None)
                row = classify(results, tokens)
                row["wrong"] = sum(not r.right for r in results)
                row["cover_misses"] = counters["cover_misses"]
                if setting["name"] == "baseline":
                    baseline = results
                if live is not None and setting["name"] != "baseline":
                    full, full_counters, _ = run(data, stream, setting, capitals, True, live)
                    row["live_wrong"] = sum(not r.right for r in full)
                    row["live_words_changed"] = sum(a.right != b.right for a, b in zip(results, full))
                    row["live_requests"] = full_counters["live_requests"]
                    row["live_lm_misses"] = full_counters["lm_misses"]
                    row["live_harm"] = sum(b.right and not r.right for b, r in zip(baseline, full))
                    row["live_gain"] = sum(r.right and not b.right for b, r in zip(baseline, full))
                row["harm"] = sum(b.right and not r.right for b, r in zip(baseline, results))
                row["gain"] = sum(r.right and not b.right for b, r in zip(baseline, results))
                report.setdefault(setting["name"], {})[f"{part}/{path.stem}"] = row
                ranks = row["ranks"]
                print(part, path.stem, setting["name"], json.dumps({k: v for k, v in row.items() if k != "ranks"}),
                      "cover_share", {n: round(sum(r < n for r in ranks) / len(ranks), 3) if ranks else None
                                      for n in CUTS}, flush=True)
    if live is not None:
        print(live.close())
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
