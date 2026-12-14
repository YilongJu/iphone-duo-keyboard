"""Shared parts of the Chinese benchmark: stream reading, the keyboard's model context, the model
client, and the rules of a right start. Standard library only, because the WSL Python has no numpy.
"""
from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[3]
STREAMS = ROOT / "build" / "personal-words" / "streams"
OUT = ROOT / "build" / "personal-words" / "bench_zh"
TOOLS = pathlib.Path(os.environ.get("PW_BENCH_ZH_TOOLS", str(pathlib.Path.home() / "pw-bench-zh")))
os.environ.setdefault("PERSONAL_SHIM", str(TOOLS / "libpersonal_shim.so"))
sys.path.insert(0, str(ROOT / "scripts" / "personal-words" / "engine"))
sys.path.insert(0, str(ROOT / "scripts" / "personal-words" / "store"))

MODEL = ROOT / "build/worktrees/zh-lm/build/zh-lm/keyboard/wenzhong2-gpt2-110m-ft.Q4_K_M.gguf"
VOCAB = ROOT / "Shared" / "wenzhong2-vocab.txt"
START_TOKEN = 511            # Shared/ChineseLanguageModel.swift
CONTEXT_IDS = 96             # LanguageModel/duo_lm_scorer.h DUO_LM_MAX_CONTEXT_TOKENS
MAX_CANDIDATES = 8           # DUO_LM_MAX_CANDIDATES
MODEL_WEIGHT = 0.5           # ChineseRerankRule.bundled
MODEL_MARGIN = 0.0
KEYBOARD_READINGS = 8        # ChineseLanguageModel.readingCount
KEYBOARD_PER_END = 4         # ChineseLanguageModel.readingsPerEnd
DEEP_READINGS = 32
DEEP_PER_END = 16
CONVERT_CAPACITY = 60        # PinyinEngine.candidates limit
# A mark that ends a sentence breaks the chain of previous words, as an English unit does.
SENTENCE_END = set("。！？!?.…\n")


def stream_path(corpus: str, split: str, person: str) -> pathlib.Path:
    return STREAMS / corpus / split / f"{person}.jsonl"


def persons(corpus: str, split: str) -> list[str]:
    return sorted(p.stem for p in (STREAMS / corpus / split).glob("*.jsonl"))


def read_units(corpus: str, split: str, person: str) -> list[dict]:
    with open(stream_path(corpus, split, person), encoding="utf-8") as handle:
        return [json.loads(line) for line in handle]


def walk(units: list[dict]):
    """Yields (index, unit, context, previous_unit_index) for each Chinese unit that is not skip.

    context: the text before the unit in its post, as the keyboard's textBeforeCursor holds it
    (a new post is a new text field). previous_unit_index: the index of the Chinese unit whose last
    word is the previous word of this unit, or None when a mark that ends a sentence, an English
    unit, a skipped Chinese unit or a new post came between."""
    post = None
    context_parts: list[str] = []
    previous = None
    for index, unit in enumerate(units):
        if unit["post"] != post:
            post = unit["post"]
            context_parts = []
            previous = None
        kind = unit["kind"]
        if kind == "zh" and not unit.get("skip"):
            yield index, unit, "".join(context_parts), previous
            previous = index
        elif kind == "zh":
            previous = None
        elif kind == "en":
            previous = None
        elif kind == "mark":
            if unit["text"] in SENTENCE_END or any(ch in SENTENCE_END for ch in unit["text"]):
                previous = None
        else:
            raise ValueError(f"unknown unit kind {kind}")
        if unit.get("space_before"):
            context_parts.append(" ")
        context_parts.append(unit["text"])


class Tokenizer:
    """Shared/ChineseTokenizer.swift: one id per code point that is not white space, [UNK] else."""

    def __init__(self) -> None:
        lines = VOCAB.read_text(encoding="utf-8").split("\n")
        self.ids = {}
        for index, line in enumerate(lines):
            self.ids.setdefault(line, index)
        self.unknown = self.ids["[UNK]"]

    def encode(self, text: str) -> list[int]:
        return [self.ids.get(ch, self.unknown) for ch in text if not ch.isspace()]


class Model:
    """A zh_predict_cli process with the keyboard's settings. Requests can be sent ahead and read
    later, so the engine work of the next unit runs while the model works."""

    def __init__(self, threads: int) -> None:
        program = TOOLS / "zh_predict_cli"
        if not program.exists():
            raise FileNotFoundError(f"{program} is missing; run build_tools.sh")
        self.process = subprocess.Popen(
            [str(program), str(MODEL), str(threads), str(START_TOKEN), "10"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True, encoding="utf-8", bufsize=1)
        ready = self.process.stdout.readline()
        if not ready.startswith("ready"):
            raise RuntimeError(f"zh_predict_cli did not start: {ready!r}")
        self.requests = 0

    def send(self, context_ids: list[int], candidates: list[list[int]]) -> int:
        """Sends the candidates in requests of at most 8; returns the count of requests sent."""
        ctx = " ".join(map(str, context_ids[-CONTEXT_IDS:]))
        sent = 0
        for start in range(0, len(candidates), MAX_CANDIDATES):
            group = candidates[start:start + MAX_CANDIDATES]
            for ids in group:
                if not ids:
                    raise ValueError("a candidate has no ids")
            self.process.stdin.write("S\t" + ctx + "\t" + "\t".join(" ".join(map(str, ids)) for ids in group) + "\n")
            sent += 1
        self.process.stdin.flush()
        self.requests += sent
        return sent

    def receive(self, requests: int) -> list[float]:
        numbers: list[float] = []
        for _ in range(requests):
            line = self.process.stdout.readline()
            if not line:
                raise RuntimeError("zh_predict_cli stopped")
            numbers.extend(float(x) for x in line.rstrip("\n").split("\t"))
        return numbers

    def score(self, context_ids: list[int], candidates: list[list[int]]) -> list[float]:
        return self.receive(self.send(context_ids, candidates))

    def close(self) -> None:
        self.process.stdin.close()
        self.process.wait()


def syllable_ends(syllables: list[str]) -> list[int]:
    """ends[k] = count of letters of the first k syllables."""
    ends = [0]
    for syllable in syllables:
        ends.append(ends[-1] + len(syllable))
    return ends


def right_start(text: str, consumed: int, rest_text: str, rest_ends: list[int]) -> int:
    """The count of characters of a right start, or 0. A candidate gives a right start when its text
    begins the rest of the intended text and it covers exactly the letters of those characters.
    rest_ends[k] = letters of the first k remaining characters."""
    n = len(text)
    if n == 0 or n > len(rest_text) or not rest_text.startswith(text):
        return 0
    return n if rest_ends[n] == consumed else 0


def first_character_accuracy(first: str, intended: str) -> tuple[int, int]:
    """(characters right at their place, characters of the intended text)."""
    right = sum(1 for a, b in zip(first, intended) if a == b)
    return right, len(intended)
