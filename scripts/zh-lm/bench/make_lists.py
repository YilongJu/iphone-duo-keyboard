"""Writes the candidate lists of the benchmark: the readings of the Pinyin engine for every case.

For each of the four case files the script runs build/zh-lm/engine/duo_cli in the mode
pinyin-nbest with nbest=8 keep=4 and writes build/zh-lm/bench/lists/SET.jsonl, one line per case:
    id, set, category, style ("tatoeba" for the Tatoeba cases), length_bin, context ("" for the
    Tatoeba cases), intended, candidates (texts in engine order), engine_scores, intended_rank
    (0-based place of the intended text in candidates, or -1)
The texts and the intended text match after normalize() of scripts/typing-evaluation/score.py.
The script also writes build/zh-lm/bench/lists/summary.json with the counts and oracle shares.

Usage, from PowerShell:
    wsl.exe -d Ubuntu -- bash /mnt/d/Github/iphone-duo-keyboard/build/worktrees/zh-lm/scripts/zh-lm/bench/make_lists.sh
"""
import json
import subprocess
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "scripts" / "typing-evaluation"))
from score import normalize  # noqa: E402

CLI = ROOT / "build" / "zh-lm" / "engine" / "duo_cli"
LEXICON = ROOT / "Shared" / "lexicon-pinyin.bin"
OUTPUT = ROOT / "build" / "zh-lm" / "bench" / "lists"
NBEST, KEEP = 8, 4
SETS = {
    "zh-context.dev": ROOT / "scripts" / "zh-lm" / "data" / "cases" / "zh-context.dev.jsonl",
    "zh-context.test": ROOT / "scripts" / "zh-lm" / "data" / "cases" / "zh-context.test.jsonl",
    "tatoeba.dev": ROOT / "scripts" / "typing-evaluation" / "cases" / "pinyin.dev.jsonl",
    "tatoeba.test": ROOT / "scripts" / "typing-evaluation" / "cases" / "pinyin.test.jsonl",
}


def read_cases(path: Path) -> list[dict]:
    with open(path, encoding="utf-8") as file:
        return [json.loads(line) for line in file]


def run_engine(cases: list[dict]) -> dict[str, list[tuple[str, float]]]:
    for case in cases:
        if "\t" in case["typed"] or "\n" in case["typed"] or "\t" in case["id"]:
            raise SystemExit(f"case {case['id']} holds a tab or a line break")
    text = "".join(f"{case['id']}\t{case['typed']}\n" for case in cases)
    completed = subprocess.run([str(CLI), "pinyin-nbest", str(LEXICON), f"nbest={NBEST}", f"keep={KEEP}"],
                               input=text.encode("utf-8"), capture_output=True, check=True)
    lines = completed.stdout.decode("utf-8").splitlines()
    if len(lines) != len(cases):
        raise SystemExit(f"duo_cli gave {len(lines)} lines for {len(cases)} cases")
    readings = {}
    for case, line in zip(cases, lines):
        fields = line.split("\t")
        if fields[0] != case["id"] or len(fields) % 2 != 1:
            raise SystemExit(f"bad duo_cli line for {case['id']}: {line!r}")
        readings[case["id"]] = [(fields[index], float(fields[index + 1])) for index in range(1, len(fields), 2)]
    return readings


def main():
    OUTPUT.mkdir(parents=True, exist_ok=True)
    summary = {"engine": str(CLI.relative_to(ROOT)), "lexicon": str(LEXICON.relative_to(ROOT)),
               "nbest": NBEST, "keep": KEEP, "sets": {}}
    for name, path in SETS.items():
        cases = read_cases(path)
        readings = run_engine(cases)
        tatoeba = name.startswith("tatoeba")
        rows = []
        for case in cases:
            texts = [text for text, _ in readings[case["id"]]]
            normal = [normalize("pinyin", text) for text in texts]
            if len(set(normal)) != len(normal):
                raise SystemExit(f"{case['id']}: two readings are equal after normalize()")
            intended = normalize("pinyin", case["intended"])
            rows.append({
                "id": case["id"], "set": name, "category": case["category"],
                "style": "tatoeba" if tatoeba else case["style"], "length_bin": case["length_bin"],
                "context": "" if tatoeba else case["context"], "intended": case["intended"],
                "candidates": texts, "engine_scores": [score for _, score in readings[case["id"]]],
                "intended_rank": normal.index(intended) if intended in normal else -1,
            })
        with open(OUTPUT / f"{name}.jsonl", "w", encoding="utf-8", newline="\n") as file:
            for row in rows:
                file.write(json.dumps(row, ensure_ascii=False) + "\n")
        count = len(rows)
        ranks = Counter(row["intended_rank"] for row in rows)
        summary["sets"][name] = {
            "cases": count,
            "cases_without_reading": sum(1 for row in rows if not row["candidates"]),
            "candidates_per_case_mean": sum(len(row["candidates"]) for row in rows) / count,
            "cases_with_8_candidates": sum(1 for row in rows if len(row["candidates"]) == NBEST),
            "engine_first_right": ranks[0], "engine_first_share": ranks[0] / count,
            "oracle_right": count - ranks[-1], "oracle_share": (count - ranks[-1]) / count,
            "intended_rank_histogram": {str(rank): ranks[rank] for rank in sorted(ranks)},
        }
        print(f"{name}: {count} cases, engine first {ranks[0] / count:.4f}, oracle {(count - ranks[-1]) / count:.4f}",
              flush=True)
    (OUTPUT / "summary.json").write_text(json.dumps(summary, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
