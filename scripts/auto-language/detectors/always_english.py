"""Baseline: the keyboard never leaves English. Every prefix gets p = 0."""
from detectors.base import Detector


class AlwaysEnglish(Detector):
    name = "always_english"

    def fit(self, dev_cases: list[dict]) -> None:
        pass

    def p_chinese(self, prefix: str) -> float:
        return 0.0

    def size_bytes(self) -> int:
        return 0
