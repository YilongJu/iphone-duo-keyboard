"""Python wrapper of personal_shim.c for the personal-word benchmark.

The wrapper loads libpersonal_shim.so with ctypes. It holds the Pinyin lexicon, the English
lexicon with the work-area supplement (as KeyboardTextController lays it), the English word
table, and one personal table per language. It uses only the standard library, because the WSL
Python has no numpy.

Build the library first (README.md). Run the smoke test with:
    python3 personal_engine.py
"""
from __future__ import annotations

import array
import ctypes
import math
import os
import pathlib
from dataclasses import dataclass

ROOT = pathlib.Path(__file__).resolve().parents[3]
LIBRARY = pathlib.Path(os.environ.get("PERSONAL_SHIM", str(pathlib.Path.home() / "personal-words-shim" / "libpersonal_shim.so")))

PINYIN = 0
ENGLISH = 1
NO_WORD = 0xFFFFFFFF
SUPPLEMENT_BIT = 0x40000000

# The settings the keyboard uses (Shared/ChineseLanguageModel.swift readingCount and
# readingsPerEnd, Shared/EnglishReranking.swift EnglishReranker.readingCount,
# Shared/KeyboardTextController.swift engineWeight and the prediction limit).
READING_COUNT = 8
READINGS_PER_END = 4
ENGLISH_READING_COUNT = 8
PREDICTION_ENGINE_WEIGHT = 0.3
PREDICTION_LIMIT = 20

OUT_SIZE = 1 << 16


@dataclass(frozen=True)
class Reading:
    """One Pinyin result: text, score, personal part, count of letters it covers."""
    text: str
    score: float
    personal: float
    consumed: int


@dataclass(frozen=True)
class EnglishReading:
    text: str
    score: float
    slip_cost: float
    as_typed: bool
    chosen: bool
    personal: float


@dataclass(frozen=True)
class PredictedWord:
    text: str
    value: float
    form: int


def _bytes(text: str | None) -> bytes | None:
    return None if text is None else text.encode("utf-8")


class PersonalEngine:
    """The typing engine with a personal table per language."""

    def __init__(self, library: pathlib.Path = LIBRARY, english_supplement: bool = True, word_table: bool = True):
        if not library.exists():
            raise FileNotFoundError(f"{library} is missing; build it as README.md says")
        lib = ctypes.CDLL(str(library))
        self._lib = lib
        u32p = ctypes.POINTER(ctypes.c_uint32)
        lib.shim_open_pinyin.argtypes = [ctypes.c_char_p]
        lib.shim_open_english.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
        lib.shim_open_word_table.argtypes = [ctypes.c_char_p]
        lib.shim_set.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_float]
        lib.shim_set_table.argtypes = [ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32,
                                       ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32]
        lib.shim_clear_table.argtypes = [ctypes.c_int]
        lib.shim_word_number.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_char_p, u32p]
        lib.shim_word_log_probability.argtypes = [ctypes.c_int, ctypes.c_uint32]
        lib.shim_word_log_probability.restype = ctypes.c_float
        lib.shim_segment.argtypes = [ctypes.c_char_p, ctypes.c_char_p, u32p, ctypes.POINTER(ctypes.c_int), ctypes.c_int]
        lib.shim_pinyin_readings.argtypes = [ctypes.c_uint32, ctypes.c_char_p, ctypes.c_int, ctypes.c_int,
                                             ctypes.c_char_p, ctypes.c_int]
        lib.shim_convert_pinyin.argtypes = [ctypes.c_uint32, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_int]
        lib.shim_correct.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_int]
        lib.shim_words_known.argtypes = [ctypes.c_char_p]
        lib.shim_english_readings.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_int, ctypes.c_int,
                                              ctypes.c_char_p, ctypes.c_int]
        lib.shim_predict.argtypes = [ctypes.c_char_p, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_int]
        lib.shim_predict_with_model.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_float, ctypes.c_char_p,
                                                ctypes.c_char_p, ctypes.c_int, ctypes.c_int, ctypes.c_char_p, ctypes.c_int]

        shared = ROOT / "Shared"
        if not lib.shim_open_pinyin(str(shared / "lexicon-pinyin.bin").encode()):
            raise RuntimeError("lexicon-pinyin.bin is not a valid lexicon")
        supplement = str(shared / "supplement-ai-software.bin") if english_supplement else ""
        if not lib.shim_open_english(str(shared / "lexicon-english.bin").encode(), supplement.encode()):
            raise RuntimeError("the English lexicon or its supplement is not valid")
        self.vocabulary = 0
        if word_table:
            if not english_supplement:
                raise ValueError("the word table belongs to the English lexicon with its supplement")
            self.vocabulary = lib.shim_open_word_table(str(shared / "word-table-smollm2.bin").encode())
            if self.vocabulary <= 0:
                raise RuntimeError("word-table-smollm2.bin does not fit the English lexicon and supplement")
        self._out = ctypes.create_string_buffer(OUT_SIZE)

    # ---- settings ----

    def set(self, language: int, name: str, value: float) -> None:
        """Sets one duo_params field by name, such as personal_mode or personal_lambda."""
        if not self._lib.shim_set(language, name.encode(), value):
            raise KeyError(f"unknown parameter {name}")

    def set_table(self, language: int, words: dict[int, float], pairs: dict[tuple[int, int], float]) -> None:
        """Sets the personal table of a language: word number -> value, (previous, word) -> value.

        Every pair's word must also be a key of `words` (Engine/duo_engine.h). The engine refuses
        a table that breaks its rules, and this raises ValueError then."""
        missing = sorted({word for _, word in pairs} - set(words))
        if missing:
            raise ValueError(f"pair words missing from the word table: {missing[:10]}")
        word_keys = sorted(words)
        pair_keys = sorted(pairs)
        word_numbers = array.array("I", word_keys)
        word_values = array.array("f", [words[key] for key in word_keys])
        pair_numbers = array.array("Q", [(previous << 32) | word for previous, word in pair_keys])
        pair_values = array.array("f", [pairs[key] for key in pair_keys])
        if word_numbers.itemsize != 4 or pair_numbers.itemsize != 8:
            raise RuntimeError("array item sizes differ from uint32 and uint64")

        def address(values: array.array) -> int | None:
            return values.buffer_info()[0] if len(values) else None

        ok = self._lib.shim_set_table(
            language, address(word_numbers), address(word_values), len(word_numbers),
            address(pair_numbers), address(pair_values), len(pair_numbers))
        if not ok:
            raise ValueError("the engine refused the personal table (duo_personal_check)")

    def clear_table(self, language: int) -> None:
        self._lib.shim_clear_table(language)

    # ---- word numbers ----

    def word_number(self, language: int, spelling: str, text: str | None) -> int | None:
        """The lexicon word number of (spelling, text), or None. English: spelling is the lower-case
        word; a text of None gives the first word of the spelling, as the engine reads a previous word."""
        number = ctypes.c_uint32()
        if not self._lib.shim_word_number(language, _bytes(spelling), _bytes(text), ctypes.byref(number)):
            return None
        return number.value

    def word_log_probability(self, language: int, number: int) -> float:
        value = self._lib.shim_word_log_probability(language, number)
        if math.isnan(value):
            raise ValueError(f"{number} names no word")
        return value

    def segment(self, letters: str, text: str, capacity: int = 64) -> list[tuple[int, int]] | None:
        """The lexicon words of committed Pinyin as (word number, end offset in the letters), or None."""
        numbers = (ctypes.c_uint32 * capacity)()
        ends = (ctypes.c_int * capacity)()
        count = self._lib.shim_segment(letters.encode(), text.encode(), numbers, ends, capacity)
        if count < 0:
            raise ValueError(f"the cover of {letters} has more than {capacity} words")
        return [(numbers[i], ends[i]) for i in range(count)] if count > 0 else None

    # ---- Pinyin ----

    def _lines(self, count: int) -> list[list[str]]:
        if count < 0:
            raise RuntimeError("the output buffer is too small")
        text = self._out.value.decode("utf-8")
        return [line.split("\t") for line in text.split("\n")[:count]]

    def pinyin_readings(self, letters: str, previous: int = NO_WORD, count: int = READING_COUNT,
                        keep_per_end: int = READINGS_PER_END) -> list[Reading]:
        """duo_pinyin_readings_after with the keyboard's counts."""
        found = self._lib.shim_pinyin_readings(previous, letters.encode(), count, keep_per_end, self._out, OUT_SIZE)
        return [Reading(f[0], float(f[1]), float(f[2]), int(f[3])) for f in self._lines(found)]

    def convert_pinyin(self, letters: str, previous: int = NO_WORD, capacity: int = 20) -> list[Reading]:
        """duo_convert_pinyin_after: the first reading, then the single-word candidates."""
        found = self._lib.shim_convert_pinyin(previous, letters.encode(), capacity, self._out, OUT_SIZE)
        return [Reading(f[0], float(f[1]), float(f[2]), int(f[3])) for f in self._lines(found)]

    # ---- English ----

    def correct(self, previous_word: str, typed: str, ends_with_space: bool = True) -> tuple[str, float, float] | None:
        found = self._lib.shim_correct(previous_word.encode(), typed.encode(), int(ends_with_space), self._out, OUT_SIZE)
        if found == 0:
            return None
        text, score, personal = self._lines(found)[0]
        return text, float(score), float(personal)

    def words_known(self, typed: str) -> bool:
        return self._lib.shim_words_known(typed.encode()) == 1

    def english_readings(self, previous_word: str, typed: str, capacity: int = ENGLISH_READING_COUNT,
                         ends_with_space: bool = True) -> list[EnglishReading] | None:
        """duo_english_readings, as EnglishTypingEngine.readings calls it."""
        found = self._lib.shim_english_readings(previous_word.encode(), typed.encode(), capacity,
                                                int(ends_with_space), self._out, OUT_SIZE)
        if found == 0:
            return None
        return [EnglishReading(f[0], float(f[1]), float(f[2]), f[3] == "1", f[4] == "1", float(f[5]))
                for f in self._lines(found)]

    def predict(self, previous_word: str, typed: str, capacity: int = PREDICTION_LIMIT) -> list[PredictedWord]:
        found = self._lib.shim_predict(previous_word.encode(), typed.encode(), capacity, self._out, OUT_SIZE)
        return [PredictedWord(f[0], float(f[1]), int(f[2])) for f in self._lines(found)]

    def predict_with_model(self, next_numbers: array.array, previous_word: str, typed: str,
                           engine_weight: float = PREDICTION_ENGINE_WEIGHT, capital_only: bool = False,
                           capacity: int = PREDICTION_LIMIT) -> list[PredictedWord]:
        """duo_predict_english_with_model. `next_numbers` is an array('f') of the model's log
        probability of every token of the word table's vocabulary."""
        if next_numbers.typecode != "f" or len(next_numbers) != self.vocabulary:
            raise ValueError(f"next_numbers must be array('f') of {self.vocabulary} numbers")
        found = self._lib.shim_predict_with_model(
            next_numbers.buffer_info()[0], len(next_numbers), engine_weight, previous_word.encode(), typed.encode(),
            int(capital_only), capacity, self._out, OUT_SIZE)
        return [PredictedWord(f[0], float(f[1]), int(f[2])) for f in self._lines(found)]


def _smoke_test() -> None:
    engine = PersonalEngine()
    print("shi:", [r.text for r in engine.convert_pinyin("shi", capacity=6)])
    target = engine.convert_pinyin("shi", capacity=6)[5]
    number = engine.word_number(PINYIN, "shi", target.text)
    engine.set_table(PINYIN, {number: 5.0}, {})
    first = engine.pinyin_readings("shi")[0]
    print(f"with value 5 on {target.text}: first reading {first.text}, personal {first.personal:.3f}")
    engine.clear_table(PINYIN)
    xue = engine.word_number(PINYIN, "xue", "学")
    print("sheng after 学:", engine.pinyin_readings("sheng", previous=xue)[0])
    print("segment 我是学生:", engine.segment("woshixuesheng", "我是学生"))
    how = engine.word_number(ENGLISH, "how", "how")
    print("hwo:", engine.correct("", "hwo"))
    engine.set_table(ENGLISH, {how: 1.0}, {})
    print("hwo with value 1 on how:", engine.correct("", "hwo"))
    print("readings:", engine.english_readings("", "hwo")[:3])
    engine.set(ENGLISH, "personal_prediction_weight", 1.0)
    print("predict ho:", [w.text for w in engine.predict("", "ho", 5)])
    zeros = array.array("f", [0.0]) * engine.vocabulary
    print("predict ho with model:", [w.text for w in engine.predict_with_model(zeros, "", "ho", capacity=5)])


if __name__ == "__main__":
    _smoke_test()
