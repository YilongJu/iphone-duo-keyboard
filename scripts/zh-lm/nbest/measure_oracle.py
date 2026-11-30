"""Measures how often the n best readings of the Pinyin engine hold the intended text.

The oracle rate at N is the share of cases whose intended text is one of the first N readings
of duo_pinyin_readings (the mode pinyin-nbest of Engine/duo_cli.c). It is the ceiling for any
re-ranker that chooses among those N readings. The script reads the Tatoeba Pinyin dev cases
(scripts/typing-evaluation/cases/pinyin.dev.jsonl) and never the test half.

For each keep value the script runs pinyin-nbest with nbest=32 once per length bin, one run at a
time, so the processor time per input of duo_cli is clean. The first N readings of a list of 32
are the list of N, because the list is sorted and each text appears once. The script also runs
the mode pinyin, the keyboard's engine today, as the baseline of the time and of N = 1.

A text matches when it equals the intended text after the normalize() of
scripts/typing-evaluation/score.py, as in the scores of run_duo_engine.py.

Usage, from the worktree root in WSL, after scripts/zh-lm/nbest/build_engines.sh:
    taskset -c 0-23 nice -n 10 python3 scripts/zh-lm/nbest/measure_oracle.py
Outputs in build/zh-lm/nbest/:
    readings.keepK.dev.tsv  the readings of every dev case: id, then text and score pairs
    baseline.dev.tsv        the output of the mode pinyin
    oracle.json             every rate, rank and time
    oracle.tsv              the table of oracle rates
"""
import json
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts" / "typing-evaluation"))
from score import normalize  # noqa: E402

CASES = ROOT / "scripts" / "typing-evaluation" / "cases" / "pinyin.dev.jsonl"
CLI = ROOT / "build" / "zh-lm" / "engine" / "duo_cli"
LEXICON = ROOT / "Shared" / "lexicon-pinyin.bin"
OUTPUT = ROOT / "build" / "zh-lm" / "nbest"
READINGS = 32
KEEP_VALUES = [1, 2, 4, 8, 16]
N_VALUES = [1, 4, 8, 16, 32]
BINS = ["2-3", "4-7", "8-20"]
TIME_LINE = re.compile(r"duo_cli: (\d+) inputs, ([0-9.]+) ms of processor time per input")


def run(arguments: list[str], cases: list[dict]) -> tuple[list[str], float]:
    text = "".join(f"{case['id']}\t{case['typed']}\n" for case in cases)
    completed = subprocess.run([str(CLI), *arguments], input=text.encode("utf-8"), capture_output=True, check=True)
    match = TIME_LINE.search(completed.stderr.decode("utf-8"))
    if match is None or int(match.group(1)) != len(cases):
        raise SystemExit(f"no time line for {len(cases)} inputs: {completed.stderr!r}")
    lines = completed.stdout.decode("utf-8").splitlines()
    if len(lines) != len(cases):
        raise SystemExit(f"{len(lines)} output lines for {len(cases)} inputs")
    return lines, float(match.group(2))


def rate(rows: list[dict], test) -> dict:
    right = sum(1 for row in rows if test(row))
    return {"right": right, "cases": len(rows), "rate": right / len(rows) if rows else None}


def main():
    OUTPUT.mkdir(parents=True, exist_ok=True)
    with open(CASES, encoding="utf-8") as file:
        cases = [json.loads(line) for line in file]
    by_bin = {name: [case for case in cases if case["length_bin"] == name] for name in BINS}
    if sum(len(rows) for rows in by_bin.values()) != len(cases):
        raise SystemExit("a case has a length bin outside " + ", ".join(BINS))
    groups = {"clean": lambda case: case["category"] == "clean",
              "slip": lambda case: case["category"] != "clean"}
    categories = sorted({case["category"] for case in cases})

    # The baseline: the mode pinyin, as the keyboard runs it today.
    baseline_lines, baseline_time = [], {}
    for name, rows in by_bin.items():
        lines, milliseconds = run(["pinyin", str(LEXICON)], rows)
        baseline_lines += lines
        baseline_time[name] = milliseconds
    baseline = dict(line.split("\t", 1) for line in baseline_lines)
    (OUTPUT / "baseline.dev.tsv").write_text("".join(line + "\n" for line in baseline_lines), encoding="utf-8", newline="\n")

    result = {"cases_file": str(CASES.relative_to(ROOT)), "readings": READINGS, "n_values": N_VALUES,
              "keep_values": KEEP_VALUES, "groups": {"clean": "category clean", "slip": "every other category"},
              "time_ms_per_input": {}, "oracle": {}, "baseline": {}}

    def weighted_time(times: dict) -> float:
        return sum(times[name] * len(by_bin[name]) for name in BINS) / len(cases)

    result["time_ms_per_input"]["baseline pinyin"] = {"all": weighted_time(baseline_time), **baseline_time}
    base_rows = [{"case": case, "right": normalize("pinyin", baseline[case["id"]]) == normalize("pinyin", case["intended"])}
                 for case in cases]
    result["baseline"] = {"all": rate(base_rows, lambda row: row["right"]),
                          **{group: rate([row for row in base_rows if test(row["case"])], lambda row: row["right"])
                             for group, test in groups.items()}}

    table = ["keep\tN\tclean\tslip\tall"]
    for keep in KEEP_VALUES:
        lines, times = [], {}
        for name, rows in by_bin.items():
            part, milliseconds = run(["pinyin-nbest", str(LEXICON), f"nbest={READINGS}", f"keep={keep}"], rows)
            lines += part
            times[name] = milliseconds
        (OUTPUT / f"readings.keep{keep}.dev.tsv").write_text("".join(line + "\n" for line in lines), encoding="utf-8", newline="\n")
        result["time_ms_per_input"][f"pinyin-nbest nbest={READINGS} keep={keep}"] = {"all": weighted_time(times), **times}

        readings = {}
        for line in lines:
            fields = line.split("\t")
            readings[fields[0]] = [normalize("pinyin", text) for text in fields[1::2]]
        rows = []
        for case in cases:
            texts = readings[case["id"]]
            intended = normalize("pinyin", case["intended"])
            rows.append({"case": case, "rank": texts.index(intended) + 1 if intended in texts else None,
                         "count": len(texts)})
            if texts and texts[0] != normalize("pinyin", baseline[case["id"]]):
                raise SystemExit(f"keep={keep}: the first reading of {case['id']} is not the output of the mode pinyin")

        entry = {"readings_per_case_mean": sum(row["count"] for row in rows) / len(rows),
                 "cases_with_fewer_than_32_readings": sum(1 for row in rows if row["count"] < READINGS),
                 "by_n": {}, "rank_histogram": {}}
        for n in N_VALUES:
            def found(row, n=n):
                return row["rank"] is not None and row["rank"] <= n
            entry["by_n"][str(n)] = {
                "all": rate(rows, found),
                **{group: rate([row for row in rows if test(row["case"])], found) for group, test in groups.items()},
                "categories": {category: rate([row for row in rows if row["case"]["category"] == category], found)
                               for category in categories},
                "length_bins": {name: rate([row for row in rows if row["case"]["length_bin"] == name], found)
                                for name in BINS},
            }
            cells = entry["by_n"][str(n)]
            table.append(f"{keep}\t{n}\t{cells['clean']['rate']:.4f}\t{cells['slip']['rate']:.4f}\t{cells['all']['rate']:.4f}")
        for row in rows:
            key = str(row["rank"]) if row["rank"] is not None else "absent"
            entry["rank_histogram"][key] = entry["rank_histogram"].get(key, 0) + 1
        if entry["by_n"]["1"]["all"]["right"] != result["baseline"]["all"]["right"]:
            raise SystemExit(f"keep={keep}: N = 1 does not equal the accuracy of the mode pinyin")
        result["oracle"][f"keep={keep}"] = entry
        print(f"keep={keep}: " + "  ".join(
            f"N={n} {entry['by_n'][str(n)]['clean']['rate']:.3f}/{entry['by_n'][str(n)]['slip']['rate']:.3f}"
            for n in N_VALUES) + f"  time {result['time_ms_per_input'][f'pinyin-nbest nbest={READINGS} keep={keep}']['all']:.2f} ms")

    (OUTPUT / "oracle.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8", newline="\n")
    (OUTPUT / "oracle.tsv").write_text("\n".join(table) + "\n", encoding="utf-8", newline="\n")
    print(f"baseline pinyin: {result['baseline']['all']['right']}/{len(cases)} right, "
          f"{result['time_ms_per_input']['baseline pinyin']['all']:.2f} ms per input")


if __name__ == "__main__":
    main()
