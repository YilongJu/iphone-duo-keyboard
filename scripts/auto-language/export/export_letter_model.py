"""Exports the letter 4-gram model of the benchmark (char_ngram_n4_aug) for the keyboard.

The script fits CharNgramN4Aug on the dev cases, the same fit that wrote the benchmark's test
predictions, and writes:
- Shared/auto-language-english.bin and Shared/auto-language-pinyin.bin: the two CNG1 model files.
- Tests/auto-language-vectors.tsv: prefixes and their log-likelihood ratios, which the
  Swift port must match (AutoLanguageTests).

It then checks the fit against predictions/char_ngram_n4_aug.test.tsv, so the shipped model is the
model the benchmark scored.

Run from the worktree root:
    PYTHONUTF8=1 uv run --with numpy --with wordfreq --with pypinyin python scripts/auto-language/export/export_letter_model.py
"""
import math
import random
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
BENCH = HERE.parent
sys.path.insert(0, str(BENCH))

import benchmark  # noqa: E402
from detectors.char_ngram import CharNgramN4Aug  # noqa: E402

REPOSITORY = BENCH.parent.parent
SHARED = REPOSITORY / "Shared"
VECTORS = REPOSITORY / "Tests" / "auto-language-vectors.tsv"


def main() -> None:
    detector = CharNgramN4Aug()
    detector.fit(benchmark.load_cases("dev"))
    english_blob, pinyin_blob = detector.blobs
    (SHARED / "auto-language-english.bin").write_bytes(english_blob)
    (SHARED / "auto-language-pinyin.bin").write_bytes(pinyin_blob)
    print("english", len(english_blob), "bytes, n-grams per order", detector.ngram_counts["english"])
    print("pinyin", len(pinyin_blob), "bytes, n-grams per order", detector.ngram_counts["pinyin"])
    print("prior", detector.prior, "temperature", detector.temperature)

    # The fit must give the benchmark's own test numbers.
    predictions = {}
    with open(BENCH / "predictions" / "char_ngram_n4_aug.test.tsv", encoding="utf-8") as handle:
        for line in handle:
            case_id, k, p = line.rstrip("\n").split("\t")
            predictions[(case_id, int(k))] = float(p)
    worst = 0.0
    checked = 0
    for case in benchmark.load_cases("test"):
        stream = case["stream"]
        for k in range(1, len(stream) + 1):
            p = detector.p_chinese(stream[:k])
            worst = max(worst, abs(p - predictions[(case["id"], k)]))
            checked += 1
    print("checked", checked, "test prefixes, largest difference", worst)
    if worst > 1e-9:
        raise SystemExit(f"the fit differs from the benchmark predictions by {worst}")

    # Test vectors: fixed prefixes plus a seeded sample of test prefixes.
    fixed = ["you ", "he ", "can ", "woxiangmai", "woxiangmaiyigeshouji ", "dh ", "the quick ",
             "pytorch ", "nihao", "women ", "i", "w", "zh", "it's ", "dan "]
    rng = random.Random(20261206)
    cases = benchmark.load_cases("test")
    sample = []
    for case in rng.sample(cases, 300):
        stream = case["stream"]
        sample.append(stream[:rng.randint(1, len(stream))])
    VECTORS.parent.mkdir(parents=True, exist_ok=True)
    with open(VECTORS, "w", encoding="utf-8", newline="\n") as handle:
        handle.write("# prefix<TAB>log ratio ln P_pinyin - ln P_english, from export_letter_model.py\n")
        for prefix in fixed + sample:
            ratio = detector.log_ratio(prefix)
            if not math.isfinite(ratio):
                raise SystemExit(f"ratio of {prefix!r} is not finite")
            handle.write(f"{prefix}\t{ratio!r}\n")
    print("wrote", len(fixed) + len(sample), "vectors to", VECTORS)


if __name__ == "__main__":
    main()
