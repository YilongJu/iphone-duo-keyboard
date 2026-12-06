"""Prints the headline numbers of every results/char_ngram*.json file, dev and test.

Run from the worktree root:
    PYTHONUTF8=1 uv run python scripts/auto-language/char_ngram_work/headlines.py
"""
import json
import sys
from pathlib import Path

sys.dont_write_bytecode = True
RESULTS = Path(__file__).resolve().parent.parent / "results"


def pct(value):
    return "-" if value is None else f"{100 * value:.1f}%"


def line(result: dict, split: str) -> str:
    half = result[split]
    if half is None:
        return f"{split}: not scored"
    positions = half["positions"]
    first = positions["first_space"]["targets"]["1%"]
    policy = half["policy"]
    return (f"{split}: AUC first_space {positions['first_space']['auc']:.3f}; recall at 1% first_space {pct(first['pinyin_recall'])} "
            f"(English false switches {pct(first['english_false_switch'])}); k=3 {pct(positions['3']['targets']['1%']['pinyin_recall'])} "
            f"({pct(positions['3']['targets']['1%']['english_false_switch'])}); k=5 {pct(positions['5']['targets']['1%']['pinyin_recall'])} "
            f"({pct(positions['5']['targets']['1%']['english_false_switch'])}); two-step recall {pct(policy['pinyin_recall'])}, "
            f"false switches {pct(policy['english_false_switch'])}, median letters {policy['letters_median']}")


def main():
    for path in sorted(RESULTS.glob("char_ngram*.json")):
        result = json.loads(path.read_text(encoding="utf-8"))
        run = result["run"]["dev"]
        speeds = {split: round(meta["us_per_call"], 2) for split, meta in result["run"].items()}
        print(f"{result['name']}: {run['size_bytes']:,} bytes, us per call {speeds}, written by {run.get('written_by')}")
        for split in ("dev", "test"):
            print("  " + line(result, split))


if __name__ == "__main__":
    main()
