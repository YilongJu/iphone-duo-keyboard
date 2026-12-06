"""Prints the keyboard's calibrated log odds for some typed prefixes, cold and with each lean.

The numbers follow AutoLanguageDetector in Shared/AutoLanguage.swift:
    L = slope * (ratio + prior) / temperature + intercept, plus or minus the lean.
Run from the worktree root:
    PYTHONUTF8=1 uv run --with numpy --with wordfreq --with pypinyin python scripts/auto-language/export/show_log_odds.py PREFIX ...
"""
import math
import sys
from pathlib import Path

BENCH = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BENCH))

import benchmark  # noqa: E402
from detectors.char_ngram import CharNgramN4Aug  # noqa: E402

SLOPE = 7.094421971446113
INTERCEPT = -0.21465101246472207
LEAN = math.log(4.0)
COMMIT = -0.511827101744493
SHOW_P = 0.6491197021529092
SHOW = SLOPE * math.log(SHOW_P / (1 - SHOW_P)) + INTERCEPT


def main() -> None:
    detector = CharNgramN4Aug()
    detector.fit(benchmark.load_cases("dev"))
    print(f"commit threshold {COMMIT:.4f}, show threshold {SHOW:.4f}, lean {LEAN:.4f}")
    for prefix in sys.argv[1:]:
        ratio = detector.log_ratio(prefix)
        cold = SLOPE * (ratio + detector.prior) / detector.temperature + INTERCEPT
        print(f"{prefix!r}: ratio {ratio:.4f}, L English lean {cold - LEAN:.4f}, L Chinese lean {cold + LEAN:.4f}")


if __name__ == "__main__":
    main()
