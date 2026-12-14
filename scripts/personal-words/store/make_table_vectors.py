"""Writes Tests/personal-table-vectors.tsv: random event streams of the benchmark's learning step and
the personal table that the Python simulation builds after each step. Tests/PersonalLearningTests.swift
and table_main.swift in this folder replay the file against Shared/PersonalLearning.swift.

The Chinese cases run the code of the Chinese benchmark itself: simulate.learn_unit (count_first,
increment_by, fixed_words) and simulate.Personal (the store-to-table step with min_fixes, min_chars,
short_scale, short_fixed_full and rebuild_every), then Personal.engine_table. The English cases run
the English benchmark's table, sim.Values.table, over a store that learns one word per commit as
sim.simulate does.

Run: uv run --no-project python -I -X utf8 scripts/personal-words/store/make_table_vectors.py

Lines (tab-separated; "-" means none):
  case NAME LANGUAGE mode gamma mu kappa gammaPair kappaPair lambda beta halfLife minUses cap capacity
       pickIncrement defaultIncrement typedIncrement correctedIncrement
       minChars shortScale shortFixedFull minFixes rebuildEvery countFirst incrementBy
       (LANGUAGE zh or en; booleans 0/1; starts an empty store)
  word NUMBER KEY LOG_PROBABILITY      (the lexicon: NUMBER "-" for a word the lexicon lacks)
  unit PREVIOUS FIRST TEXT KEY [KEY ...]   (zh: learn_unit with first_right = FIRST == TEXT)
  enword PREVIOUS INCREMENT KEY        (en: one commit of one word, settled at once)
  table WORD_COUNT PAIR_COUNT           (then WORD_COUNT lines "w NUMBER VALUE" and PAIR_COUNT lines
                                         "p PREVIOUS WORD VALUE", in ascending order)
Keys: zh:letters:text or en:text. Values are Python reprs, "-inf" included.
"""

from __future__ import annotations

import math
import random
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "scripts" / "personal-words" / "bench_zh"))
sys.path.insert(0, str(ROOT / "scripts" / "personal-words" / "bench_en"))
import store as S  # noqa: E402
import simulate  # noqa: E402
import sim  # noqa: E402

OUT = ROOT / "Tests" / "personal-table-vectors.tsv"

# Chinese words: (letters, text). Short and long words, two texts for one spelling, and a spelling
# that is the start of another.
ZH_WORDS = [
    ("ni", "你"), ("hao", "好"), ("nihao", "你好"), ("shi", "是"), ("shi", "事"), ("shijie", "世界"),
    ("wo", "我"), ("women", "我们"), ("xue", "学"), ("xuesheng", "学生"), ("li", "李"), ("lei", "雷"),
    ("de", "的"), ("zhongguo", "中国"), ("zhongguoren", "中国人"), ("jintian", "今天"), ("tian", "天"),
    ("shouji", "手机"), ("ji", "机"), ("ai", "爱"),
]
# Characters that a wrong first candidate can show in place of the right ones.
WRONG = "拟号师市窝雪离类得终今添收及哀"
EN_WORDS = ["the", "a", "i", "hello", "world", "ai", "llm", "pytorch", "teh", "wrold", "gpu", "ok", "xqz", "zzk"]
EN_UNKNOWN = {"teh", "wrold", "xqz", "zzk"}


def show_key(key: str) -> str:
    return ":".join(key.split(S.FIELD_SEPARATOR))


def num(x: float) -> str:
    return "-inf" if x == -math.inf else repr(float(x))


class Writer:
    def __init__(self) -> None:
        self.lines: list[str] = []

    def case(self, name: str, language: str, settings: S.Settings, setting: simulate.Setting | None,
             table_fields: tuple) -> None:
        s = settings
        fields = [name, language, s.mode, s.gamma, s.mu, s.kappa, s.gamma_pair, s.kappa_pair, s.lambda_, s.beta,
                  s.half_life, s.min_uses, s.cap, s.capacity, s.pick_increment, s.default_increment,
                  s.typed_increment, s.corrected_increment, *table_fields]
        self.lines.append("case\t" + "\t".join(
            ("1" if f else "0") if isinstance(f, bool) else (f if isinstance(f, str) else repr(f)) for f in fields))

    def table(self, words: dict, pairs: dict) -> None:
        self.lines.append(f"table\t{len(words)}\t{len(pairs)}")
        for number in sorted(words):
            self.lines.append(f"w\t{number}\t{num(words[number])}")
        for previous, word in sorted(pairs):
            self.lines.append(f"p\t{previous}\t{word}\t{num(pairs[(previous, word)])}")


def random_store(rng: random.Random, mode: str, half_life: float, capacity: int) -> S.Settings:
    settings = S.Settings(mode=mode, gamma=rng.uniform(0.3, 2.0), mu=rng.uniform(5, 500), kappa=rng.uniform(0.5, 4.0),
                          gamma_pair=rng.uniform(0.0, 2.0), kappa_pair=rng.uniform(0.5, 4.0),
                          lambda_=rng.uniform(0.05, 0.5), beta=rng.uniform(0.0, 1.0), half_life=half_life,
                          min_uses=rng.choice([1, 2, 3]), cap=rng.uniform(0.8, 6.0), capacity=capacity,
                          pick_increment=rng.choice([1.0, 2.0, 3.0]), default_increment=rng.choice([0.25, 0.5, 1.0]),
                          typed_increment=rng.choice([0.5, 1.0]), corrected_increment=rng.choice([0.5, 0.75]))
    settings.validate()
    return settings


def wrong_first(rng: random.Random, text: str) -> str:
    """A first candidate that differs from the text: other characters at some places, or a shorter
    or longer text."""
    kind = rng.random()
    if kind < 0.6:
        chars = list(text)
        for _ in range(rng.choice([1, 1, 2])):
            chars[rng.randrange(len(chars))] = rng.choice(WRONG)
        changed = "".join(chars)
        return changed if changed != text else text + rng.choice(WRONG)
    if kind < 0.8 and len(text) > 1:
        return text[:rng.randrange(1, len(text))]
    return text + rng.choice(WRONG)


def chinese_case(w: Writer, seed: int, mode: str, half_life: float, rules: dict) -> None:
    rng = random.Random(seed)
    capacity = rng.choice([4, 6, 40])
    store_settings = random_store(rng, mode, half_life, capacity)
    if mode == S.INTERPOLATE and rules["short_scale"] not in (0.0, 1.0):
        rules = dict(rules, short_scale=1.0)
    setting = simulate.Setting(name=f"zh-{seed}", old_memory=False, personal_weight=0.0,
                               rebuild_every=rules["rebuild_every"], use_previous=False,
                               count_first=rules["count_first"], increment_by=rules["increment_by"],
                               min_chars=rules["min_chars"], short_scale=rules["short_scale"],
                               short_fixed_full=rules["short_fixed_full"], min_fixes=rules["min_fixes"],
                               pairs_across_units=False, store=store_settings)
    w.case(f"zh-{mode}-{half_life}-{seed}", "zh", store_settings, setting,
           (rules["min_chars"], rules["short_scale"], rules["short_fixed_full"], rules["min_fixes"],
            rules["rebuild_every"], rules["count_first"], rules["increment_by"]))
    numbers = {}
    for index, (letters, text) in enumerate(ZH_WORDS):
        key = S.zh_key(letters, text)
        number = 1000 + 7 * index
        numbers[key] = number
        w.lines.append(f"word\t{number}\t{show_key(key)}\t{repr(-rng.uniform(2.0, 16.0))}")
    personal = simulate.Personal(setting)
    # The background log probabilities, read back from the lines just written.
    for line in w.lines[-len(numbers):]:
        _, number, key_text, lp = line.split("\t")
        personal.word_lp[int(number)] = float(lp)
    keys = list(numbers)
    previous = None
    for _ in range(70):
        words = [rng.choice(keys) for _ in range(rng.choice([1, 1, 2, 2, 3, 4]))]
        text = "".join(k.split(S.FIELD_SEPARATOR)[2] for k in words)
        first = text if rng.random() < 0.45 else wrong_first(rng, text)
        unit = simulate.UnitResult(first == text, 0, False, False, 0, len(text), first)
        pairs = [(numbers[k], k) for k in words]
        simulate.learn_unit(personal, setting, pairs, numbers[previous] if previous else None, unit, text)
        w.lines.append("\t".join(["unit", show_key(previous) if previous else "-", first, text,
                                  *[show_key(k) for k in words]]))
        table_words, table_pairs = personal.engine_table()
        w.table(table_words, table_pairs)
        # A mark that ends a sentence, an English unit or a new post breaks the chain.
        previous = None if rng.random() < 0.2 else words[-1]


def english_case(w: Writer, seed: int, mode: str, half_life: float) -> None:
    rng = random.Random(seed)
    store_settings = random_store(rng, mode, half_life, rng.choice([5, 8, 40]))
    w.case(f"en-{mode}-{half_life}-{seed}", "en", store_settings, None, (1, 1.0, False, 0, 1, True, "unit"))
    lexicon = {}
    for index, word in enumerate(EN_WORDS):
        if word in EN_UNKNOWN:
            lexicon[word] = None
            w.lines.append(f"word\t-\ten:{word}\t-")
        else:
            entry = (2000 + 3 * index, -rng.uniform(2.0, 14.0))
            lexicon[word] = entry
            w.lines.append(f"word\t{entry[0]}\ten:{word}\t{repr(entry[1])}")
    store = S.PersonalWords(store_settings)
    increments = [store_settings.typed_increment, store_settings.corrected_increment, store_settings.pick_increment]
    for _ in range(25):
        previous = None
        for _ in range(rng.choice([1, 3, 6, 9])):
            word = rng.choice(EN_WORDS)
            increment = rng.choice(increments)
            key = S.en_key(word)
            store.commit([key], previous, increment)
            store.settle()
            w.lines.append("\t".join(["enword", show_key(previous) if previous else "-", repr(increment),
                                      show_key(key)]))
            previous = key
        table = sim.Values(store, lexicon).table()
        w.table(*table)


def main() -> None:
    w = Writer()
    seed = 1
    rule_sets = [
        dict(count_first=True, increment_by="unit", min_chars=1, short_scale=1.0, short_fixed_full=False,
             min_fixes=0, rebuild_every=1),
        dict(count_first=True, increment_by="unit", min_chars=2, short_scale=0.5, short_fixed_full=False,
             min_fixes=0, rebuild_every=7),
        dict(count_first=False, increment_by="word", min_chars=2, short_scale=0.0, short_fixed_full=True,
             min_fixes=0, rebuild_every=5),
        dict(count_first=True, increment_by="word", min_chars=3, short_scale=0.25, short_fixed_full=False,
             min_fixes=1, rebuild_every=200),
        dict(count_first=False, increment_by="unit", min_chars=1, short_scale=1.0, short_fixed_full=False,
             min_fixes=2, rebuild_every=3),
    ]
    for mode in S.MODES:
        for half_life in (0.0, 9.0, 60.0):
            for rules in rule_sets:
                chinese_case(w, seed, mode, half_life, rules)
                seed += 1
    for mode in (S.MDI, S.COUNT):
        for half_life in (0.0, 9.0, 60.0):
            english_case(w, seed, mode, half_life)
            seed += 1
    text = "# Written by scripts/personal-words/store/make_table_vectors.py from simulate.py and sim.py. Do not edit.\n"
    text += "\n".join(w.lines) + "\n"
    OUT.write_bytes(text.encode("utf-8"))
    counts = {}
    for line in w.lines:
        counts[line.split("\t")[0]] = counts.get(line.split("\t")[0], 0) + 1
    print(f"wrote {OUT} with {len(w.lines)} lines: {counts}")


if __name__ == "__main__":
    main()
