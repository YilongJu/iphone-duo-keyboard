"""Sets the threshold at which a sentence that started in Chinese mode switches to English
before its first space, for the letter 4-gram model (char_ngram_n4_aug).

The keyboard's log odds of a prefix (Shared/AutoLanguage.swift) are
    L = slope * logit(p) + intercept + lean,
with the lean toward Chinese, because the sentence started in Chinese mode. The keyboard switches
to English as soon as L <= T on a prefix of at least MIN_LETTERS letters before the first space.
T comes from the dev half: at most TARGET of the dev Chinese streams switch early. The script
then reads the test half once and reports both halves.

Run from the worktree root:
    PYTHONUTF8=1 uv run --with numpy python scripts/auto-language/context/english_early_threshold.py
"""
import json
import math
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
BENCH = HERE.parent
sys.path.insert(0, str(BENCH))

import benchmark  # noqa: E402

SLOPE = 7.094421971446113
INTERCEPT = -0.21465101246472207
LEAN = math.log(4.0)
TARGET = 0.005
MIN_LETTERS = 2


def lowest_odds(split: str) -> list[tuple[dict, float, int]]:
    """For every stream: the case, the lowest L before the first space, and the k where L first
    reaches that low point. A stream with no prefix of MIN_LETTERS letters gets +inf."""
    cases = {case["id"]: case for case in benchmark.load_cases(split)}
    scores = defaultdict(dict)
    with open(BENCH / "predictions" / f"char_ngram_n4_aug.{split}.tsv", encoding="utf-8") as handle:
        for line in handle:
            case_id, k, p = line.rstrip("\n").split("\t")
            scores[case_id][int(k)] = float(p)
    result = []
    for case_id, case in cases.items():
        stream = case["stream"]
        space = stream.find(" ")
        last = len(stream) if space == -1 else space
        values = []
        for k in range(MIN_LETTERS, last + 1):
            p = min(max(scores[case_id][k], 1e-12), 1 - 1e-12)
            values.append((SLOPE * math.log(p / (1 - p)) + INTERCEPT + LEAN, k))
        if values:
            low = min(values)
            result.append((case, low[0], low[1]))
        else:
            result.append((case, math.inf, 0))
    return result


def rates(rows, threshold):
    zh = [r for r in rows if r[0]["language"] == "zh"]
    en = [r for r in rows if r[0]["language"] == "en"]
    zh_wrong = sum(r[1] <= threshold for r in zh) / len(zh)
    en_caught = [r for r in en if r[1] <= threshold]
    letters = sorted(r[2] for r in en_caught)
    median = letters[len(letters) // 2] if letters else None
    by_category = defaultdict(lambda: [0, 0])
    for case, low, _ in rows:
        by_category[case["category"]][1] += 1
        by_category[case["category"]][0] += low <= threshold
    return {
        "chinese_switched_early": round(zh_wrong, 4),
        "english_switched_early": round(len(en_caught) / len(en), 4),
        "median_letters_for_english": median,
        "per_category": {name: round(a / b, 4) for name, (a, b) in sorted(by_category.items())},
    }


def main() -> None:
    dev = lowest_odds("dev")
    zh_lows = sorted(r[1] for r in dev if r[0]["language"] == "zh")
    # The highest T at which at most TARGET of dev Chinese streams have L <= T.
    allowed = int(math.floor(TARGET * len(zh_lows)))
    threshold = zh_lows[allowed] - 1e-9 if allowed < len(zh_lows) else math.inf
    test = lowest_odds("test")
    out = {"threshold": threshold, "target": TARGET, "min_letters": MIN_LETTERS,
           "dev": rates(dev, threshold), "test": rates(test, threshold)}
    (HERE / "english_early_threshold.json").write_text(json.dumps(out, indent=1), encoding="utf-8")
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
