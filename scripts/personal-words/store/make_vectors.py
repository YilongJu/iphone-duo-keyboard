"""Writes Tests/personal-words-vectors.tsv: operation sequences on the personal store with the
numbers that store.py gives after each step. Tests/PersonalWordsTests.swift and main.swift in this
folder replay the file against Shared/PersonalWords.swift.

Run: uv run --no-project python -I -X utf8 scripts/personal-words/store/make_vectors.py

Lines (tab-separated; "-" means none):
  case NAME mode gamma mu kappa gammaPair kappaPair lambda beta halfLife minUses cap capacity
       pickIncrement defaultIncrement typedIncrement correctedIncrement   (starts an empty store)
  commit PREVIOUS INCREMENT WORD [WORD ...]
  settle | cancel
  takeback TYPED PREVIOUS
  word KEY BACKGROUND_LOG_PROBABILITY DECAYED_COUNT USES VALUE
  pair PREVIOUS WORD DECAYED_COUNT USES VALUE
  store TICK WORD_ENTRIES PAIR_ENTRIES MASS_ZH MASS_EN PENDING(0/1)
Keys: zh:letters:text or en:text.
"""

from __future__ import annotations

import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import store as S  # noqa: E402

ROOT = Path(__file__).resolve().parents[3]
OUT = ROOT / "Tests" / "personal-words-vectors.tsv"


def parse_key(text: str) -> str:
    parts = text.split(":")
    if parts[0] == "zh" and len(parts) == 3:
        return S.zh_key(parts[1], parts[2])
    if parts[0] == "en" and len(parts) == 2:
        return S.en_key(parts[1])
    raise ValueError(text)


def show_key(key: str) -> str:
    return ":".join(key.split("\x1f"))


def num(x: float | None) -> str:
    return "-" if x is None else repr(float(x))


class Writer:
    def __init__(self) -> None:
        self.lines: list[str] = []
        self.store: S.PersonalWords | None = None
        self.background: dict[str, float] = {}

    def case(self, name: str, **kw) -> None:
        settings = S.Settings(**kw)
        self.store = S.PersonalWords(settings)
        s = settings
        fields = [name, s.mode, s.gamma, s.mu, s.kappa, s.gamma_pair, s.kappa_pair, s.lambda_, s.beta, s.half_life,
                  s.min_uses, s.cap, s.capacity, s.pick_increment, s.default_increment, s.typed_increment,
                  s.corrected_increment]
        self.lines.append("case\t" + "\t".join(f if isinstance(f, str) else repr(f) for f in fields))

    def commit(self, previous: str | None, increment: float, *words: str) -> None:
        self.store.commit([parse_key(w) for w in words], None if previous is None else parse_key(previous), increment)
        self.lines.append("\t".join(["commit", previous or "-", repr(float(increment)), *words]))

    def settle(self) -> None:
        self.store.settle()
        self.lines.append("settle")

    def cancel(self) -> None:
        self.store.cancel()
        self.lines.append("cancel")

    def takeback(self, typed: str, previous: str | None) -> None:
        self.store.take_back(parse_key(typed), None if previous is None else parse_key(previous))
        self.lines.append(f"takeback\t{typed}\t{previous or '-'}")

    def word(self, key_text: str, background: float) -> None:
        key = parse_key(key_text)
        entry = self.store.word_entry(key)
        value = self.store.word_value(key, lambda: background)
        self.lines.append("\t".join(["word", key_text, repr(background), num(entry and entry[0]),
                                     "-" if entry is None else str(entry[1]), num(value)]))

    def pair(self, previous: str, word: str) -> None:
        p, w = parse_key(previous), parse_key(word)
        entry = self.store.pair_entry(p, w)
        value = self.store.pair_value(p, w)
        self.lines.append("\t".join(["pair", previous, word, num(entry and entry[0]),
                                     "-" if entry is None else str(entry[1]), num(value)]))

    def state(self) -> None:
        st = self.store
        self.lines.append("\t".join(["store", str(st.tick), str(st.word_entry_count), str(st.pair_entry_count),
                                     num(st.mass("zh")), num(st.mass("en")), "1" if st.pending else "0"]))


NI = "zh:ni:你"
NIHAO = "zh:nihao:你好"
HAO = "zh:hao:好"
LI = "zh:li:李"
LEI = "zh:lei:雷"
SHIJIE = "zh:shijie:世界"
HELLO = "en:hello"
WORLD = "en:world"
AI = "en:ai"
THE = "en:the"


def scripted(w: Writer) -> None:
    # Decay and minUses, mode count.
    w.case("decay-and-min-uses", mode=S.COUNT, gamma=1.5, kappa=2.0, half_life=4.0, min_uses=2, cap=100.0,
           capacity=50)
    w.commit(None, 1.0, NIHAO)
    w.word(NIHAO, -5.0)
    w.state()
    w.settle()
    w.word(NIHAO, -5.0)  # one use: no value yet
    w.state()
    for _ in range(3):
        w.commit(None, 1.0, HELLO)
        w.settle()
    w.word(NIHAO, -5.0)  # decayed over 3 ticks
    w.commit(None, 2.0, NIHAO)
    w.settle()
    w.word(NIHAO, -5.0)
    w.word(HELLO, -3.0)
    w.state()

    # Cap, both word and pair, mode count.
    w.case("cap", mode=S.COUNT, gamma=10.0, kappa=0.5, gamma_pair=10.0, kappa_pair=0.5, half_life=0.0, min_uses=1,
           cap=2.0, capacity=50)
    w.commit(None, 1.0, HELLO, WORLD)
    w.settle()
    w.word(HELLO, -2.0)
    w.pair(HELLO, WORLD)
    w.state()

    # mdi with very low and ordinary background probabilities.
    w.case("mdi", mode=S.MDI, gamma=0.7, mu=50.0, gamma_pair=0.4, kappa_pair=3.0, half_life=10.0, min_uses=1,
           cap=8.0, capacity=50)
    w.commit(None, 1.0, LI)
    w.settle()
    w.commit(LI, 0.5, LEI)  # a pair across two commits
    w.settle()
    for lp in (-1.0, -9.5, -40.0, -800.0):
        w.word(LI, lp)
        w.word(LEI, lp)
    w.pair(LI, LEI)
    w.pair(LEI, LI)
    w.state()

    # Interpolate: masses per language, word and pair values, a pair above its previous word.
    w.case("interpolate", mode=S.INTERPOLATE, half_life=6.0, min_uses=1, cap=3.0, capacity=4,
           pick_increment=3.0, default_increment=1.0)
    w.commit(None, 1.0, NI, HAO)
    w.settle()
    w.commit(HAO, 3.0, SHIJIE)  # pair count 3 above the count of HAO: value 0
    w.settle()
    w.commit(None, 1.0, HELLO, WORLD)
    w.settle()
    for k in (NI, HAO, SHIJIE, HELLO, WORLD):
        w.word(k, -4.0)
    w.pair(NI, HAO)
    w.pair(HAO, SHIJIE)
    w.pair(HELLO, WORLD)
    w.state()
    # A fifth word drops the lowest; the pair of a dropped previous word has no value.
    w.commit(WORLD, 1.0, AI)
    w.settle()
    for k in (NI, HAO, SHIJIE, HELLO, WORLD, AI):
        w.word(k, -4.0)
    w.pair(NI, HAO)
    w.pair(WORLD, AI)
    w.state()

    # Drop ties with no decay: equal counts drop the older update first.
    w.case("drop-ties", mode=S.COUNT, half_life=0.0, min_uses=1, cap=100.0, capacity=3)
    for k in (HELLO, WORLD, AI, THE):
        w.commit(None, 1.0, k)
        w.settle()
        w.state()
    for k in (HELLO, WORLD, AI, THE):
        w.word(k, -3.0)
    w.commit(None, 1.0, AI)
    w.settle()
    w.commit(None, 1.0, HELLO)  # HELLO is new again, count 1, oldest equal is WORLD
    w.settle()
    for k in (HELLO, WORLD, AI, THE):
        w.word(k, -3.0)
    w.state()

    # Drop ties with equal count and tick: the key in byte order decides. Pairs keep 2 * capacity.
    w.case("drop-pairs", mode=S.COUNT, half_life=8.0, min_uses=1, cap=100.0, capacity=1)
    w.commit(None, 1.0, HELLO, WORLD, AI, THE, HELLO)
    w.settle()
    for prev, word in ((HELLO, WORLD), (WORLD, AI), (AI, THE), (THE, HELLO)):
        w.pair(prev, word)
    for k in (HELLO, WORLD, AI, THE):
        w.word(k, -3.0)
    w.state()

    # Settle, cancel and take-back.
    w.case("pending", mode=S.COUNT, half_life=5.0, min_uses=1, cap=100.0, capacity=50,
           pick_increment=2.5, corrected_increment=0.75, typed_increment=1.25)
    w.commit(THE, 0.75, WORLD)  # a correction "wrold" -> "world"
    w.state()
    w.word(WORLD, -2.0)
    w.cancel()
    w.state()
    w.settle()  # nothing pending
    w.state()
    w.commit(THE, 0.75, WORLD)
    w.takeback("en:wrold", THE)
    w.state()
    w.settle()
    w.word(WORLD, -2.0)
    w.word("en:wrold", -2.0)
    w.pair(THE, "en:wrold")
    w.pair(THE, WORLD)
    w.takeback(AI, THE)  # a take-back with nothing pending records the typed word
    w.settle()
    w.word(AI, -2.0)
    w.pair(THE, AI)
    w.state()


def random_case(w: Writer, mode: str, half_life: float, seed: int) -> None:
    rng = random.Random(seed)
    vocab = [NI, NIHAO, HAO, LI, LEI, SHIJIE, HELLO, WORLD, AI, THE, "en:ok", "zh:de:的"]
    background = {k: -rng.uniform(1.0, 14.0) for k in vocab}
    increments = [0.5, 1.0, 1.5, 3.0]
    capacity = rng.choice([3, 4, 5])
    w.case(f"random-{mode}-{half_life}-{seed}", mode=mode, gamma=rng.uniform(0.3, 2.0), mu=rng.uniform(5, 500),
           kappa=rng.uniform(0.5, 4.0), gamma_pair=rng.uniform(0.3, 2.0), kappa_pair=rng.uniform(0.5, 4.0),
           half_life=half_life, min_uses=rng.choice([1, 2, 3]), cap=rng.uniform(1.5, 6.0), capacity=capacity,
           pick_increment=3.0, default_increment=1.0)
    previous = None
    for step in range(110):
        op = rng.random()
        st = w.store
        if op < 0.6:
            if st.pending is not None:
                w.settle()
            words = [rng.choice(vocab) for _ in range(rng.choice([1, 1, 1, 2, 3]))]
            prev = previous if rng.random() < 0.7 else None
            w.commit(prev, rng.choice(increments), *words)
            previous = words[-1]
        elif op < 0.8:
            w.settle()
        elif op < 0.9:
            w.cancel()
        else:
            typed = rng.choice(vocab)
            w.takeback(typed, previous)
            previous = typed
        w.state()
        for k in rng.sample(vocab, 3):
            w.word(k, background[k])
        for _ in range(2):
            w.pair(rng.choice(vocab), rng.choice(vocab))
        if step % 20 == 19:
            for k in sorted(st._words.entries):
                kt = show_key(k)
                w.word(kt, background[kt])
            for p, q in st.pair_keys():
                w.pair(show_key(p), show_key(q))


def main() -> None:
    w = Writer()
    scripted(w)
    seed = 1
    for mode in S.MODES:
        for half_life in (0.0, 7.0, 30.0):
            random_case(w, mode, half_life, seed)
            seed += 1
    text = "# Written by scripts/personal-words/store/make_vectors.py from store.py. Do not edit.\n"
    text += "\n".join(w.lines) + "\n"
    OUT.write_bytes(text.encode("utf-8"))
    counts = {}
    for line in w.lines:
        counts[line.split("\t")[0]] = counts.get(line.split("\t")[0], 0) + 1
    print(f"wrote {OUT} with {len(w.lines)} lines: {counts}")


if __name__ == "__main__":
    main()
