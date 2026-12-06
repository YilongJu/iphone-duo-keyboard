"""Negative control for recount.py: the recount must notice one changed prediction.

The script copies the dev and test prediction files of one method to a temporary folder. In the
test copy it raises the first-space p of the lowest-scoring English stream to 1.0, so exactly one
more English stream switches. The script points recount.py at that folder and checks that the
recount differs from results/<method>.json by exactly one English stream (1/6,295).

Usage, from the worktree root:
    PYTHONUTF8=1 uv run --with numpy python scripts/auto-language/audit/negative_control.py
"""
import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import recount  # noqa: E402

METHOD = "char_ngram_n4_aug"


def main():
    recount.dev_cases, recount.test_cases = recount.read_cases("dev"), recount.read_cases("test")
    original = recount.recount(METHOD)
    worst, _ = recount.compare_with_results(original)
    print(f"unchanged files: largest gap to results json {abs(worst[1] - worst[2]):.2e}")
    test = original["_halves"][1]
    english = [i for i in range(len(test.cases)) if not test.zh[i]]
    target = min(english, key=lambda i: test.at_first_space[i])
    case = test.cases[target]
    k = recount.first_space_length(case["stream"])
    with tempfile.TemporaryDirectory() as folder:
        folder = Path(folder)
        for split in ("dev", "test"):
            for suffix in ("tsv", "meta.json"):
                shutil.copy(recount.PREDICTIONS / f"{METHOD}.{split}.{suffix}", folder / f"{METHOD}.{split}.{suffix}")
        path = folder / f"{METHOD}.test.tsv"
        lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
        changed = 0
        for index, line in enumerate(lines):
            case_id, k_text, _ = line.rstrip("\n").split("\t")
            if case_id == case["id"] and int(k_text) == k:
                lines[index] = f"{case_id}\t{k}\t1.0\n"
                changed += 1
        path.write_text("".join(lines), encoding="utf-8", newline="\n")
        recount.PREDICTIONS = folder
        altered = recount.recount(METHOD)
    gap = altered["test"]["fs_1%"] - original["test"]["fs_1%"]
    worst, _ = recount.compare_with_results(altered)
    print(f"changed {changed} line ({case['id']} k={k}, p was {test.at_first_space[target]!r})")
    print(f"test English false switches at the dev 1% cut: {original['test']['fs_1%']:.6f} -> {altered['test']['fs_1%']:.6f} "
          f"(difference {gap:.6f}, one stream is {1 / 6295:.6f})")
    print(f"largest gap to results json after the change: {worst[0]} {abs(worst[1] - worst[2]):.2e}")
    ok = changed == 1 and abs(gap - 1 / 6295) < 1e-12 and abs(worst[1] - worst[2]) > 0
    print("NEGATIVE CONTROL CAUGHT THE CHANGE" if ok else "NEGATIVE CONTROL FAILED")


if __name__ == "__main__":
    main()
