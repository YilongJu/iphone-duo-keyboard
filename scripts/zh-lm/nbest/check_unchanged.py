"""Checks that the n-best change keeps every existing output of the typing engine.

The script runs two builds of Engine/duo_cli.c on the same inputs and compares their outputs
byte for byte:
  before: build/zh-lm/engine-before/duo_cli, the engine of the last commit
  after:  build/zh-lm/engine/duo_cli, the engine of this worktree
scripts/zh-lm/nbest/build_engines.sh builds both.

It also checks the first reading of the mode pinyin-nbest: for each keep value, the first text
and score of every input must equal the output of the mode pinyin with score=1.

Usage, from the worktree root in WSL:
    taskset -c 0-23 nice -n 10 python3 scripts/zh-lm/nbest/check_unchanged.py
Outputs: build/zh-lm/nbest/unchanged/, one .tsv file per run and summary.json.
The script stops with an error when a check fails.
"""
import concurrent.futures
import hashlib
import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
CASES = ROOT / "scripts" / "typing-evaluation" / "cases"
OUTPUT = ROOT / "build" / "zh-lm" / "nbest" / "unchanged"
ENGINES = {"before": ROOT / "build" / "zh-lm" / "engine-before" / "duo_cli",
           "after": ROOT / "build" / "zh-lm" / "engine" / "duo_cli"}
PINYIN = ROOT / "Shared" / "lexicon-pinyin.bin"
ENGLISH = ROOT / "Shared" / "lexicon-english.bin"
SUPPLEMENT = ROOT / "Shared" / "supplement-ai-software.bin"
# Single-threaded runs at the same time. 8 of 32 logical cores stay well under the ceiling.
WORKERS = 8
KEEP_VALUES = [1, 2, 4, 8, 16]


def load(name: str) -> list[dict]:
    with open(CASES / name, encoding="utf-8") as file:
        return [json.loads(line) for line in file]


def pinyin_input(cases: list[dict]) -> str:
    return "".join(f"{case['id']}\t{case['typed']}\n" for case in cases)


def english_input(cases: list[dict]) -> str:
    # The input of scripts/typing-evaluation/run_duo_engine.py: the word right before the typed text.
    lines = []
    for case in cases:
        context = case.get("context", "")
        lines.append(f"{case['id']}\t{context.split(' ')[-1] if context else ''}\t{case['typed']}\n")
    return "".join(lines)


def run(engine: Path, arguments: list[str], text: str) -> tuple[bytes, str]:
    completed = subprocess.run([str(engine), *arguments], input=text.encode("utf-8"), capture_output=True, check=True)
    return completed.stdout, completed.stderr.decode("utf-8").strip()


def main():
    OUTPUT.mkdir(parents=True, exist_ok=True)
    pinyin_halves = {half: pinyin_input(load(f"pinyin.{half}.jsonl")) for half in ("dev", "test")}
    english_files = ["english.dev.jsonl", "english.test.jsonl", "english-symbols.dev.jsonl",
                     "english-comma-slip.dev.jsonl", "english-semicolon.dev.jsonl",
                     "english-apostrophe-words.dev.jsonl", "english-domain.dev.jsonl"]
    english_inputs = {name.removesuffix(".jsonl"): english_input(load(name)) for name in english_files}

    # name -> (arguments, input text). The first two are the checks that the task names.
    comparisons = {}
    for half, text in pinyin_halves.items():
        comparisons[f"pinyin.{half}"] = (["pinyin", str(PINYIN)], text)
    comparisons["english.dev"] = (["english", str(ENGLISH)], english_inputs["english.dev"])
    for half, text in pinyin_halves.items():
        comparisons[f"pinyin-score.{half}"] = (["pinyin", str(PINYIN), "score=1"], text)
        comparisons[f"pinyin-candidates16.{half}"] = (["pinyin", str(PINYIN), "candidates=16"], text)
    for name, text in english_inputs.items():
        if name != "english.dev":
            comparisons[name] = (["english", str(ENGLISH)], text)
    comparisons["english.dev+supplement"] = (["english", str(ENGLISH), f"supplement={SUPPLEMENT}"], english_inputs["english.dev"])
    comparisons["english-domain.dev+supplement"] = (
        ["english", str(ENGLISH), f"supplement={SUPPLEMENT}"], english_inputs["english-domain.dev"])

    jobs = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=WORKERS) as pool:
        for name, (arguments, text) in comparisons.items():
            for side, engine in ENGINES.items():
                jobs[(name, side)] = pool.submit(run, engine, arguments, text)
        for half, text in pinyin_halves.items():
            for keep in KEEP_VALUES:
                jobs[(f"pinyin-nbest64-keep{keep}.{half}", "after")] = pool.submit(
                    run, ENGINES["after"], ["pinyin-nbest", str(PINYIN), "nbest=64", f"keep={keep}"], text)
        results = {key: job.result() for key, job in jobs.items()}

    summary = {"comparisons": {}, "first_reading": {}}
    failed = []
    for name, (arguments, text) in comparisons.items():
        before, before_time = results[(name, "before")]
        after, after_time = results[(name, "after")]
        (OUTPUT / f"{name}.before.tsv").write_bytes(before)
        (OUTPUT / f"{name}.after.tsv").write_bytes(after)
        same = before == after
        entry = {"arguments": arguments[:1] + arguments[2:], "inputs": text.count("\n"),
                 "output_lines": after.count(b"\n"), "identical": same,
                 "sha256_before": hashlib.sha256(before).hexdigest(), "sha256_after": hashlib.sha256(after).hexdigest(),
                 "time_before": before_time, "time_after": after_time}
        summary["comparisons"][name] = entry
        print(f"{name:34s} {entry['inputs']:6d} inputs  identical={same}  sha256={entry['sha256_after'][:16]}")
        if not same or entry["output_lines"] != entry["inputs"]:
            failed.append(name)

    for half in pinyin_halves:
        reference = {}
        for line in results[(f"pinyin-score.{half}", "after")][0].decode("utf-8").splitlines():
            fields = line.split("\t")
            reference[fields[0]] = (fields[1], fields[2])
        for keep in KEEP_VALUES:
            name = f"pinyin-nbest64-keep{keep}.{half}"
            output, time_report = results[(name, "after")]
            (OUTPUT / f"{name}.tsv").write_bytes(output)
            lines = output.decode("utf-8").splitlines()
            mismatches = []
            for line in lines:
                fields = line.split("\t")
                first = (fields[1], fields[2]) if len(fields) >= 3 else None
                if first != reference[fields[0]]:
                    mismatches.append({"id": fields[0], "nbest_first": first, "pinyin": reference[fields[0]]})
            entry = {"inputs": len(reference), "output_lines": len(lines), "first_differs": len(mismatches),
                     "examples": mismatches[:5], "time": time_report}
            summary["first_reading"][name] = entry
            print(f"{name:34s} {len(lines):6d} lines   first reading differs in {len(mismatches)}  ({time_report})")
            if mismatches or len(lines) != len(reference):
                failed.append(name)

    summary["failed"] = failed
    (OUTPUT / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8", newline="\n")
    if failed:
        raise SystemExit(f"FAILED: {failed}")
    print("all checks passed")


if __name__ == "__main__":
    main()
