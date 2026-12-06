"""Shared helpers of the auto language benchmark: paths, case loading, stream positions, and
the Pinyin syllable parser.

The case builder, the runner, the scorer and the detectors all import this module. So they all
agree on where the first space falls and on what counts as valid Pinyin.
"""
import json
from functools import lru_cache
from pathlib import Path

HERE = Path(__file__).resolve().parent
CASES_DIR = HERE / "cases"
DATA_DIR = HERE / "data"
PREDICTIONS_DIR = HERE / "predictions"
RESULTS_DIR = HERE / "results"
SPLITS = ("dev", "test")

SYLLABLES_FILE = DATA_DIR / "pinyin_syllables.txt"
ENGLISH_WORDS_FILE = DATA_DIR / "english_words.txt"

# A stream holds only these characters.
STREAM_CHARACTERS = set("abcdefghijklmnopqrstuvwxyz' ")
STREAM_MAX_LENGTH = 40
# The longest standard syllable has six letters ("zhuang", "shuang", "chuang").
LONGEST_SYLLABLE = 6


def load_cases(split: str) -> list[dict]:
    """Every case of one half, in file order."""
    if split not in SPLITS:
        raise ValueError(f"unknown split {split!r}, expected one of {SPLITS}")
    path = CASES_DIR / f"{split}.jsonl"
    if not path.exists():
        raise FileNotFoundError(f"{path} is missing; run build_cases.py first")
    with path.open(encoding="utf-8") as lines:
        return [json.loads(line) for line in lines]


def first_space_k(stream: str) -> int:
    """Characters typed up to and including the first space, or the stream length without one."""
    index = stream.find(" ")
    return index + 1 if index >= 0 else len(stream)


def second_space_k(stream: str) -> int:
    """Characters typed up to and including the second space, or the stream length without one."""
    first = stream.find(" ")
    if first < 0:
        return len(stream)
    second = stream.find(" ", first + 1)
    return second + 1 if second >= 0 else len(stream)


def first_segment(stream: str) -> str:
    """The characters before the first space, or the whole stream without one."""
    return stream.split(" ", 1)[0]


def current_segment(prefix: str) -> str:
    """The last run of characters without a space: the word being typed, or the word a final
    space has just ended."""
    stripped = prefix.rstrip(" ")
    return stripped.rsplit(" ", 1)[-1]


@lru_cache(maxsize=1)
def pinyin_syllables() -> frozenset[str]:
    """The toneless Pinyin syllables of data/pinyin_syllables.txt."""
    words = [line.strip() for line in SYLLABLES_FILE.read_text(encoding="utf-8").splitlines()]
    return frozenset(word for word in words if word and not word.startswith("#"))


@lru_cache(maxsize=1)
def pinyin_syllable_prefixes() -> frozenset[str]:
    """Every non-empty prefix of a syllable, the whole syllable included."""
    return frozenset(syllable[:end] for syllable in pinyin_syllables() for end in range(1, len(syllable) + 1))


@lru_cache(maxsize=1)
def english_words() -> frozenset[str]:
    """The fixed English word list of data/english_words.txt."""
    words = [line.strip() for line in ENGLISH_WORDS_FILE.read_text(encoding="utf-8").splitlines()]
    return frozenset(word for word in words if word and not word.startswith("#"))


def _reachable(letters: str, syllables: frozenset[str]) -> list[bool]:
    """reachable[end] is True when letters[:end] splits into whole syllables."""
    reachable = [True] + [False] * len(letters)
    for end in range(1, len(letters) + 1):
        for start in range(max(0, end - LONGEST_SYLLABLE), end):
            if reachable[start] and letters[start:end] in syllables:
                reachable[end] = True
                break
    return reachable


def _piece_parses(piece: str, open_end: bool) -> bool:
    syllables = pinyin_syllables()
    reachable = _reachable(piece, syllables)
    if reachable[-1]:
        return True
    if not open_end:
        return False
    prefixes = pinyin_syllable_prefixes()
    return any(reachable[start] and piece[start:] in prefixes for start in range(max(0, len(piece) - LONGEST_SYLLABLE), len(piece)))


def parses_as_pinyin(segment: str, open_end: bool) -> bool:
    """True when every letter of the segment splits into valid toneless Pinyin syllables.

    An apostrophe separates syllables, as in "xi'an", so each piece between apostrophes must
    parse on its own. With open_end, the last syllable may be a prefix of a valid syllable, and
    the segment may end with the apostrophe just typed.
    """
    if not segment:
        return False
    pieces = segment.split("'")
    for piece in pieces[:-1]:
        if not piece or not _piece_parses(piece, open_end=False):
            return False
    last = pieces[-1]
    if not last:
        return open_end and len(pieces) > 1
    return _piece_parses(last, open_end=open_end)
