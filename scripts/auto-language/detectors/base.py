"""The interface every auto language detector implements.

run_detector.py creates the detector with no arguments and calls fit() once with the dev cases.
The runner then calls p_chinese() for every prefix of every stream, k = 1 to the stream length,
stream by stream in file order. p_chinese() must depend only on the prefix and on what fit()
learned. A detector may cache work between calls. The same prefix must always get the same number.
"""


class Detector:
    # The method name. Prediction and result files take this name, so use letters, digits and
    # underscores only, and keep it unique among the methods.
    name: str = ""

    def fit(self, dev_cases: list[dict]) -> None:
        """Learns from the dev cases (dicts from cases/dev.jsonl). Test cases never reach fit()."""
        raise NotImplementedError

    def p_chinese(self, prefix: str) -> float:
        """The probability, from 0 to 1, that the person typing this prefix of a stream is typing
        Pinyin. The prefix holds lower case letters, apostrophes and single spaces, and never
        starts with a space. Higher means more likely Chinese; the scorer only uses the order of
        the numbers and the thresholds it sets on dev."""
        raise NotImplementedError

    def size_bytes(self) -> int:
        """The bytes the method would ship in the app: tables, word lists and model weights."""
        raise NotImplementedError
