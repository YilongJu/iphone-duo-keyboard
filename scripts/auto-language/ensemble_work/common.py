"""Shared helpers of the ensemble work: paths, case loading, base predictions as stream tables.

Every script in this folder imports this module first. The module puts scripts/auto-language on
sys.path, so benchmark.py and score.py import from there.
"""
import json
import sys
import zlib
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402

import benchmark  # noqa: E402
import score  # noqa: E402

OUT_DIR = HERE / "out"

# The groups the hard-case table reports, in order. Each name is a score.py group.
HARD_GROUPS = [
    ("en_first_segment_parses_as_pinyin", "English first word that is valid Pinyin (you, he, she, can)"),
    ("en_tatoeba_slip", "English with a slip in the first word"),
    ("en_domain", "English AI and software sentences"),
    ("zh_clause_slip", "Pinyin clause with a slip"),
    ("zh_initials", "Pinyin initials"),
    ("zh_word_commit", "Pinyin typed word by word"),
]

FOLDS = 5


def fold_of(source: str) -> int:
    """The stacker fold of a dev stream: a fixed hash of its source, so one source stays in one fold."""
    return zlib.crc32(source.encode("utf-8")) % FOLDS


def load_half(split: str, names: list[str]):
    """The cases of one half and, per method, a score.Half built from its prediction file."""
    cases = benchmark.load_cases(split)
    halves, metas = {}, {}
    for name in names:
        predictions, meta = score.load_predictions(name, split, cases)
        halves[name] = score.Half(cases, predictions)
        metas[name] = meta
    return cases, halves, metas


def load_result(name: str) -> dict:
    path = benchmark.RESULTS_DIR / f"{name}.json"
    if not path.exists():
        raise SystemExit(f"{path} is missing")
    return json.loads(path.read_text(encoding="utf-8"))


def all_result_names() -> list[str]:
    return sorted(path.stem for path in benchmark.RESULTS_DIR.glob("*.json") if path.name != "summary.json")


def load_meta(name: str, split: str) -> dict:
    path = benchmark.PREDICTIONS_DIR / f"{name}.{split}.meta.json"
    if not path.exists():
        raise SystemExit(f"{path} is missing")
    return json.loads(path.read_text(encoding="utf-8"))


def logit(p: np.ndarray) -> np.ndarray:
    """Log odds of p. p is clipped to [1e-12, 1 - 1e-12], because some files hold p = 0."""
    clipped = np.clip(np.asarray(p, dtype=float), 1e-12, 1.0 - 1e-12)
    return np.log(clipped) - np.log1p(-clipped)


def write_tsv(path: Path, header: list[str], rows: list[list]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as output:
        output.write("\t".join(header) + "\n")
        for row in rows:
            output.write("\t".join("" if value is None else str(value) for value in row) + "\n")
