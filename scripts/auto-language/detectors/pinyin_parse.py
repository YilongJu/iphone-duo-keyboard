"""Baseline: p = 1 when every letter of the current segment splits into valid toneless Pinyin
syllables, else p = 0. The last syllable may be a prefix of a valid syllable.

The current segment is the last run of characters without a space (benchmark.current_segment).
The syllables come from data/pinyin_syllables.txt, which the method would ship as text.
"""
import benchmark
from detectors.base import Detector


class PinyinParse(Detector):
    name = "pinyin_parse"

    def fit(self, dev_cases: list[dict]) -> None:
        self.syllables = benchmark.pinyin_syllables()

    def p_chinese(self, prefix: str) -> float:
        return 1.0 if benchmark.parses_as_pinyin(benchmark.current_segment(prefix), open_end=True) else 0.0

    def size_bytes(self) -> int:
        return len("\n".join(sorted(self.syllables)).encode("utf-8"))
