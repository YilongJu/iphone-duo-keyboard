"""Prints the headline numbers of the rule detectors from results/rules_*.json.

For each method and half: AUC at the first space; Pinyin recall at the 1% English false-switch
target at the first space, after 3 characters and after 5 characters (with the false-switch rate
on that half); the two-step policy numbers; and the first-space recall per group.

Usage, from the worktree root:
    PYTHONUTF8=1 uv run python scripts/auto-language/detectors/rules_report.py [name ...]
"""
import json
import sys
from pathlib import Path

RESULTS = Path(__file__).resolve().parents[1] / "results"


def pct(value) -> str:
    return "-" if value is None else f"{100 * value:.1f}%"


def main():
    names = sys.argv[1:] or sorted(path.stem for path in RESULTS.glob("rules*.json"))
    for name in names:
        result = json.loads((RESULTS / f"{name}.json").read_text(encoding="utf-8"))
        for split in ("dev", "test"):
            half = result.get(split)
            if half is None:
                continue
            run = result["run"][split]
            positions = half["positions"]
            parts = []
            for position in ("first_space", "3", "5"):
                target = positions[position]["targets"]["1%"]
                parts.append(f"{position}: recall {pct(target['pinyin_recall'])} at {pct(target['english_false_switch'])} English")
            policy = half["policy"]
            print(f"{name} {split}: {run['size_bytes']:,} bytes, {run['us_per_call']:.1f} us per call; "
                  f"AUC at first space {positions['first_space']['auc']:.3f}; " + "; ".join(parts)
                  + f"; policy recall {pct(policy['pinyin_recall'])}, English false switches {pct(policy['english_false_switch'])} "
                  f"(early {pct(policy['english_early_false_switch'])}), Pinyin switched early {pct(policy['pinyin_early_switch_rate'])}, "
                  f"median letters {policy['letters_median']}, 90th percentile {policy['letters_p90']}")
            groups = half["groups"]
            print("    first space at 1%: " + ", ".join(
                f"{group} {pct(entry['positions']['first_space']['rate']['1%'])}" for group, entry in groups.items()))


if __name__ == "__main__":
    main()
