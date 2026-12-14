"""The personal store of docs/personal-word-counts-design.md ("Personal store"), in Python.

The same math, the same order of float operations and the same API as Shared/PersonalWords.swift,
so the benchmark gets the numbers that the keyboard will get. make_vectors.py writes
Tests/personal-words-vectors.tsv from this file, and the Swift tests replay that file.

Keys are strings: zh_key("nihao", "你好") and en_key("Hello"). Every default setting is a placeholder
that the benchmark sets.
"""

from __future__ import annotations

import heapq
import math
from dataclasses import dataclass

MDI = "mdi"
COUNT = "count"
INTERPOLATE = "interpolate"
MODES = (MDI, COUNT, INTERPOLATE)

FIELD_SEPARATOR = "\x1f"
PAIR_SEPARATOR = "\x1e"


def zh_key(letters: str, text: str) -> str:
    """The key of a Chinese word: the letters of its spelling and its text."""
    if not letters or not text:
        raise ValueError("a Chinese personal word key needs letters and text")
    _check_field(letters)
    _check_field(text)
    return "zh\x1f" + letters + "\x1f" + text


def en_key(text: str) -> str:
    """The key of an English word: its lower-case text."""
    if not text:
        raise ValueError("a personal word key needs a text")
    _check_field(text)
    return "en\x1f" + text.lower()


def pair_key(previous: str, word: str) -> str:
    return previous + "\x1e" + word


def _check_field(field: str) -> None:
    if FIELD_SEPARATOR in field or PAIR_SEPARATOR in field:
        raise ValueError("a personal word key cannot hold the characters U+001E or U+001F")


@dataclass(frozen=True)
class Settings:
    mode: str = MDI                  # placeholder
    gamma: float = 1.0               # placeholder
    mu: float = 100.0                # placeholder
    kappa: float = 1.0               # placeholder
    gamma_pair: float = 1.0          # placeholder
    kappa_pair: float = 1.0          # placeholder
    lambda_: float = 0.1             # placeholder, used by the engine in mode interpolate
    beta: float = 0.5                # placeholder, used by the engine in mode interpolate
    half_life: float = 2000.0        # placeholder, 0 means no decay
    min_uses: int = 2                # placeholder
    cap: float = 5.0                 # placeholder
    capacity: int = 20000            # placeholder, word entries; pairs get twice as many
    pick_increment: float = 1.0      # placeholder
    default_increment: float = 0.5   # placeholder
    typed_increment: float = 1.0     # placeholder
    corrected_increment: float = 0.5 # placeholder

    def validate(self) -> None:
        def finite(x: float) -> bool:
            return math.isfinite(x)

        checks = [
            (self.mode in MODES, f"mode must be one of {MODES}"),
            (finite(self.gamma) and self.gamma >= 0, "gamma must be finite and at least 0"),
            (finite(self.mu) and self.mu > 0, "mu must be finite and above 0"),
            (finite(self.kappa) and self.kappa > 0, "kappa must be finite and above 0"),
            (finite(self.gamma_pair) and self.gamma_pair >= 0, "gamma_pair must be finite and at least 0"),
            (finite(self.kappa_pair) and self.kappa_pair > 0, "kappa_pair must be finite and above 0"),
            (0 <= self.lambda_ <= 1, "lambda must be from 0 to 1"),
            (0 <= self.beta <= 1, "beta must be from 0 to 1"),
            (finite(self.half_life) and self.half_life >= 0, "half_life must be finite and at least 0"),
            (isinstance(self.min_uses, int) and self.min_uses >= 0, "min_uses must be an int, at least 0"),
            (not math.isnan(self.cap), "cap must be a number"),
            (isinstance(self.capacity, int) and self.capacity >= 1, "capacity must be an int, at least 1"),
        ]
        for name in ("pick_increment", "default_increment", "typed_increment", "corrected_increment"):
            value = getattr(self, name)
            checks.append((finite(value) and value > 0, f"{name} must be finite and above 0"))
        for ok, message in checks:
            if not ok:
                raise ValueError(message)


def decay(count: float, entry_tick: int, now: int, half_life: float) -> float:
    """d * 2^(-(now - t) / halfLife), and d itself for halfLife 0."""
    if half_life == 0:
        return count
    return count * 2.0 ** (-(now - entry_tick) / half_life)


def softplus(x: float) -> float:
    """ln(1 + e^x) without overflow."""
    if x > 0:
        return x + math.log1p(math.exp(-x))
    return math.log1p(math.exp(x))


def score(count: float, tick: int, half_life: float) -> float:
    """The drop order: all decayed counts fall at one rate, so log2(d) + t / halfLife orders the
    entries by decayed count at every tick. Ties go to the older update, then to the key."""
    if half_life == 0:
        return math.log2(count)
    return math.log2(count) + tick / half_life


class _Table:
    """Entries [count, tick, uses, stamp] and a heap of (score, tick, key, stamp). An update pushes
    a new heap item and leaves the old one stale, so a drop skips stale items."""

    __slots__ = ("entries", "heap", "half_life")

    def __init__(self, half_life: float) -> None:
        self.entries: dict[str, list] = {}
        self.heap: list[tuple] = []
        self.half_life = half_life

    def record(self, key: str, increment: float, tick: int, stamp: int) -> None:
        h = self.half_life
        old = self.entries.get(key)
        if old is None:
            count = increment
            uses = 1
        else:
            if h == 0:
                count = old[0] + increment
            else:
                count = old[0] * 2.0 ** (-(tick - old[1]) / h) + increment
            uses = old[2] + 1
        self.insert(key, count, tick, uses, stamp)

    def insert(self, key: str, count: float, tick: int, uses: int, stamp: int) -> None:
        h = self.half_life
        self.entries[key] = [count, tick, uses, stamp]
        s = math.log2(count) if h == 0 else math.log2(count) + tick / h
        heapq.heappush(self.heap, (s, tick, key, stamp))
        if len(self.heap) > 2 * len(self.entries) + 64:
            self.heap = [(score(e[0], e[1], h), e[1], k, e[3]) for k, e in self.entries.items()]
            heapq.heapify(self.heap)

    def remove_lowest(self, now: int) -> tuple[str, float]:
        heap = self.heap
        entries = self.entries
        while True:
            if not heap:
                raise AssertionError("the drop order of the personal store lost an entry")
            _, _, key, stamp = heapq.heappop(heap)
            entry = entries.get(key)
            if entry is not None and entry[3] == stamp:
                del entries[key]
                return key, decay(entry[0], entry[1], now, self.half_life)


class PersonalWords:
    """One entry per word and one per word pair, each with a decayed count d, the tick t of its
    last update and its use count n. Commits wait as pending until settle()."""

    def __init__(self, settings: Settings) -> None:
        settings.validate()
        self.settings = settings
        self.tick = 0
        self.pending: tuple | None = None  # (words, previous, increment)
        self._words = _Table(settings.half_life)
        self._pairs = _Table(settings.half_life)
        # Per language: [decayed total of the word entries, its tick, number of word entries].
        self._masses = {"zh": [0.0, 0, 0], "en": [0.0, 0, 0]}
        self._stamp = 0

    # Counting

    def commit(self, words: list[str], previous: str | None, increment: float) -> None:
        if self.pending is not None:
            raise RuntimeError("settle or cancel the pending commit before the next commit")
        if not words:
            raise ValueError("a commit needs at least one word")
        if not (math.isfinite(increment) and increment > 0):
            raise ValueError("an increment must be finite and above 0")
        self.pending = (tuple(words), previous, increment)

    def cancel(self):
        """Drops the pending commit and returns it, or None."""
        pending = self.pending
        self.pending = None
        return pending

    def take_back(self, typed: str, previous: str | None) -> None:
        """Drops the pending correction and records the typed word as pending with pick_increment."""
        self.pending = None
        self.commit([typed], previous, self.settings.pick_increment)

    def settle(self) -> None:
        pending = self.pending
        if pending is None:
            return
        self.pending = None
        words, previous, increment = pending
        h = self.settings.half_life
        word_table = self._words
        pair_table = self._pairs
        for word in words:
            mass = self._masses[word[:2]]
            if word not in word_table.entries:
                mass[2] += 1
            self._stamp += 1
            tick = self.tick
            word_table.record(word, increment, tick, self._stamp)
            mass[0] = decay(mass[0], mass[1], tick, h) + increment
            mass[1] = tick
            if previous is not None:
                self._stamp += 1
                pair_table.record(previous + "\x1e" + word, increment, tick, self._stamp)
            self._drop_entries_above_capacity()
            self.tick = tick + 1
            previous = word

    def _drop_entries_above_capacity(self) -> None:
        capacity = self.settings.capacity
        h = self.settings.half_life
        tick = self.tick
        words = self._words
        while len(words.entries) > capacity:
            key, decayed_count = words.remove_lowest(tick)
            mass = self._masses[key[:2]]
            mass[0] = decay(mass[0], mass[1], tick, h) - decayed_count
            mass[1] = tick
            mass[2] -= 1
            if mass[2] == 0:
                mass[0] = 0.0
        pairs = self._pairs
        while len(pairs.entries) > 2 * capacity:
            pairs.remove_lowest(tick)

    # Values

    def word_value(self, key: str, background_log_probability) -> float | None:
        """The personal value of a word, or None with no entry or fewer than min_uses uses.
        background_log_probability() gives the background log probability; called in mode mdi only."""
        entry = self._words.entries.get(key)
        s = self.settings
        if entry is None or entry[2] < s.min_uses:
            return None
        count = decay(entry[0], entry[1], self.tick, s.half_life)
        mode = s.mode
        if mode == MDI:
            log_probability = background_log_probability()
            if not math.isfinite(log_probability):
                raise ValueError(f"the background log probability of {key!r} is not finite")
            value = s.gamma * softplus(math.log(count) - math.log(s.mu) - log_probability)
        elif mode == COUNT:
            value = s.gamma * math.log1p(count / s.kappa)
        else:
            value = min(0.0, math.log(count / self.mass(key[:2])))
        return min(value, s.cap)

    def pair_value(self, previous: str, word: str) -> float | None:
        """The personal value of a pair, or None with no entry or fewer than min_uses uses; in mode
        interpolate also None when the previous word has no entry."""
        entry = self._pairs.entries.get(previous + "\x1e" + word)
        s = self.settings
        if entry is None or entry[2] < s.min_uses:
            return None
        count = decay(entry[0], entry[1], self.tick, s.half_life)
        if s.mode == INTERPOLATE:
            previous_entry = self._words.entries.get(previous)
            if previous_entry is None:
                return None
            previous_count = decay(previous_entry[0], previous_entry[1], self.tick, s.half_life)
            value = min(0.0, math.log(count / previous_count))
        else:
            value = s.gamma_pair * math.log1p(count / s.kappa_pair)
        return min(value, s.cap)

    def word_entry(self, key: str) -> tuple[float, int] | None:
        """(decayed count, uses) or None."""
        entry = self._words.entries.get(key)
        if entry is None:
            return None
        return decay(entry[0], entry[1], self.tick, self.settings.half_life), entry[2]

    def pair_entry(self, previous: str, word: str) -> tuple[float, int] | None:
        entry = self._pairs.entries.get(previous + "\x1e" + word)
        if entry is None:
            return None
        return decay(entry[0], entry[1], self.tick, self.settings.half_life), entry[2]

    def mass(self, language: str) -> float:
        """The total decayed count of the word entries of "zh" or "en" at the current tick."""
        mass = self._masses[language]
        return decay(mass[0], mass[1], self.tick, self.settings.half_life)

    @property
    def word_entry_count(self) -> int:
        return len(self._words.entries)

    @property
    def pair_entry_count(self) -> int:
        return len(self._pairs.entries)

    def word_keys(self) -> list[str]:
        return sorted(self._words.entries)

    def pair_keys(self) -> list[tuple[str, str]]:
        return [tuple(k.split("\x1e")) for k in sorted(self._pairs.entries)]
