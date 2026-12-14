"""Strip cache with the previous word, for persons whose precompute was written before the fix of
sim.strip_previous_word. The precompute of those persons gave duo_predict_english an empty
previous word for every strip call.

For each finished precompute file of a part, the script walks the intended text of the person's
stream (sim.strip_keys), calls duo_predict_english once per distinct (previous word, prefix) with
PREDICTION_DEPTH words and no personal table, and writes
    build/personal-words/bench_en/strip/<corpus>/<split>/<person>.json
with the predicted words and the lexicon entries (word number, log probability) of every predicted
word and previous word. The precompute files stay as they are. replay.py and sweep.py read the
strip only from these files (sim.load_person).

Check: every key with an empty previous word that the precompute also holds must give the same
predicted words and values. A difference means another engine build, and the script stops.

A person whose strip file exists is skipped. Engine only, no language model.

Usage, in WSL from this folder:
    nice -n 19 python3 repair_strip.py hn/dev blogs/dev
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import time
from pathlib import Path

import sim
from personal_engine import ENGLISH, LIBRARY, PersonalEngine


def repair_person(precompute: Path, stream_path: Path, out: Path, engine, shim: dict) -> dict:
    started = time.monotonic()
    data = json.loads(precompute.read_text(encoding="utf-8"))
    old = data["predict"]
    stream = sim.load_stream(stream_path)
    predict: dict = {}
    lexicon: dict = {}

    def note(word: str) -> None:
        word = word.lower()
        if word in lexicon:
            return
        number = engine.word_number(ENGLISH, word, None) if word else None
        lexicon[word] = None if number is None else [number, engine.word_log_probability(ENGLISH, number)]

    calls = 0
    for previous_word, prefix in sim.strip_keys(stream):
        calls += 1
        key = f"{previous_word}\t{prefix}"
        if key in predict:
            continue
        listed = engine.predict(previous_word, prefix, sim.PREDICTION_DEPTH)
        predict[key] = [[p.text, p.value] for p in listed]
        for p in listed:
            note(p.text)
        if previous_word:
            note(previous_word)
    checked = 0
    for key, listed in predict.items():
        if key in old:
            if old[key] != listed:
                raise SystemExit(f"{precompute.stem}: key {key!r} gives other predicted words than the precompute; "
                                 f"the engine build differs")
            checked += 1
    with_previous = sum(1 for k in predict if k.split("\t", 1)[0])
    summary = {"calls": calls, "keys": len(predict), "keys_with_previous_word": with_previous,
               "keys_checked_against_precompute": checked, "old_keys": len(old),
               "seconds": time.monotonic() - started}
    result = {"person": data["person"], "prediction_depth": sim.PREDICTION_DEPTH, "shim": shim,
              "predict": predict, "lexicon": lexicon, "summary": summary}
    out.parent.mkdir(parents=True, exist_ok=True)
    temporary = out.with_suffix(".tmp")
    temporary.write_text(json.dumps(result), encoding="utf-8")
    os.replace(temporary, out)
    return summary


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--precompute", type=Path, default=sim.OUT / "precompute")
    parser.add_argument("--out", type=Path, default=sim.OUT / "strip")
    parser.add_argument("parts", nargs="+", help="corpus/split, as hn/dev")
    arguments = parser.parse_args()
    engine = PersonalEngine()
    library = Path(LIBRARY)
    shim = {"path": str(library), "sha256": hashlib.sha256(library.read_bytes()).hexdigest(),
            "mtime": library.stat().st_mtime}
    for part in arguments.parts:
        corpus, split = part.split("/")
        folder = arguments.precompute / corpus / split
        files = sorted(p for p in folder.glob("*.json") if not p.name.startswith("state"))
        if not files:
            raise SystemExit(f"no finished persons in {folder}")
        for path in files:
            out = arguments.out / corpus / split / f"{path.stem}.json"
            if out.exists():
                print(f"{part} {path.stem}: done before", flush=True)
                continue
            summary = repair_person(path, sim.STREAMS / corpus / split / f"{path.stem}.jsonl", out, engine, shim)
            print(f"{part} {path.stem}: {json.dumps(summary)}", flush=True)


if __name__ == "__main__":
    main()
