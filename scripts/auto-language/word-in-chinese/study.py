"""Chooses the rule that types a word inside a Chinese sentence as English.

Inside a sentence that the keyboard types in Chinese, each run of letters typed after a
committed candidate is one word. The rule reads the word's letters and says English or
Chinese. Two signals:
  - parses: every letter splits into Pinyin syllables, the last one possibly unfinished
    (benchmark.parses_as_pinyin with open_end=True).
  - L: the keyboard's calibrated log odds that the letters are Pinyin, with the lean toward
    Chinese (AutoLanguageDetector.logOdds with previousWasChinese true).
  - initials: the letters are the first letters of a word of two or more syllables in
    Shared/pinyin-dictionary.txt, as "nh" for 你好. The keyboard offers that word.
  - one syllable: the letters are exactly one Pinyin syllable, as "she" for 设.
The rule: a word of one letter or one syllable stays Chinese. Otherwise English when
L <= threshold_parses for a word that parses, and when
L <= threshold_other for a word that neither parses nor reads as initials. A word that reads
as initials and does not parse stays Chinese.

Chinese words: the first segments of the Chinese cases (zh_clause, zh_clause_slip,
zh_word_commit, zh_initials). English words: the words of the en_domain cases, and the
hand list english_in_chinese.txt of English words that people type inside Chinese text.
The thresholds come from the dev half, with at most 0.2 percent of the Chinese words without
a slip typed as English. The slipped Chinese words (zh_clause_slip) are reported apart. The test half reports the rates.

Run from the repository root:
    PYTHONUTF8=1 uv run --with numpy --with wordfreq --with pypinyin python scripts/auto-language/word-in-chinese/study.py
"""
import json
import math
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

import benchmark  # noqa: E402
from detectors.char_ngram import CharNgramN4Aug  # noqa: E402

SLOPE = 7.094421971446113
INTERCEPT = -0.21465101246472207
LEAN = math.log(4.0)
CHINESE_BUDGET = 0.002
DICTIONARY = HERE.parent.parent.parent / "Shared" / "pinyin-dictionary.txt"


def chinese_words(cases, slipped, category=None):
    return [
        case["first_segment"] for case in cases
        if case["language"] == "zh" and (case["category"] == "zh_clause_slip") == slipped
        and (category is None or case["category"] == category)
    ]


def initials_keys():
    keys = set()
    for line in DICTIONARY.read_text(encoding="utf-8").splitlines():
        spelling = line.split("\t")[0]
        if " " in spelling:
            keys.add("".join(part[0] for part in spelling.split(" ")))
    return keys


INITIALS = initials_keys()


def domain_words(cases):
    words = set()
    for case in cases:
        if case["category"] != "en_domain":
            continue
        for word in case["stream"].split():
            if word.replace("'", "").isalpha() and word.isascii():
                words.add(word)
    return sorted(words)


def hand_words():
    lines = (HERE / "english_in_chinese.txt").read_text(encoding="utf-8").splitlines()
    return [line.strip().lower() for line in lines if line.strip() and not line.startswith("#")]


def score(detector, words):
    odds = []
    parses = []
    initials = []
    single = []
    for word in words:
        single.append(len(word) < 2 or word in benchmark.pinyin_syllables())
        ratio = detector.log_ratio(word + " ")
        odds.append(SLOPE * (ratio + detector.prior) / detector.temperature + INTERCEPT + LEAN)
        parses.append(benchmark.parses_as_pinyin(word, open_end=True))
        initials.append(word.replace("'", "") in INITIALS)
    return np.array(odds), np.array(parses), np.array(initials), np.array(single)


def english_share(odds, parses, initials, single, t_parses, t_other):
    return ~single & np.where(parses, odds <= t_parses, ~initials & (odds <= t_other))


def main():
    detector = CharNgramN4Aug()
    dev = benchmark.load_cases("dev")
    test = benchmark.load_cases("test")
    detector.fit(dev)

    sets = {
        "dev": {"zh": chinese_words(dev, False), "zh_slip": chinese_words(dev, True), "en": domain_words(dev)},
        "test": {"zh": chinese_words(test, False), "zh_slip": chinese_words(test, True), "en": domain_words(test)},
    }
    scored = {
        half: {lang: score(detector, words) for lang, words in groups.items()} for half, groups in sets.items()
    }
    hand = hand_words()
    hand_scored = score(detector, hand)

    # Grid on dev: keep Chinese false English at the budget or less, take the most English.
    zh = scored["dev"]["zh"]
    en = scored["dev"]["en"]
    grid = np.arange(-15.0, 8.01, 0.05)
    best = None
    for t_parses in grid:
        for t_other in grid:
            if t_other < t_parses:
                continue
            zh_rate = english_share(*zh, t_parses, t_other).mean()
            if zh_rate > CHINESE_BUDGET:
                continue
            en_rate = english_share(*en, t_parses, t_other).mean()
            key = (en_rate, -zh_rate, t_parses, t_other)
            if best is None or key > best:
                best = key
    _, _, t_parses, t_other = best

    result = {"threshold_parses": round(float(t_parses), 4), "threshold_other": round(float(t_other), 4), "halves": {}}
    for half, cases in (("dev", dev), ("test", test)):
        zh_flags = english_share(*scored[half]["zh"], t_parses, t_other)
        slip_flags = english_share(*scored[half]["zh_slip"], t_parses, t_other)
        en_flags = english_share(*scored[half]["en"], t_parses, t_other)
        en_parses = scored[half]["en"][1]
        result["halves"][half] = {
            "chinese_words": int(zh_flags.size),
            "chinese_typed_as_english": float(zh_flags.mean()),
            "chinese_typed_as_english_examples": [w for w, f in zip(sets[half]["zh"], zh_flags) if f][:30],
            "chinese_typed_as_english_by_category": {
                category: float(english_share(*score(detector, chinese_words(cases, False, category)), t_parses, t_other).mean())
                for category in ("zh_clause", "zh_word_commit", "zh_initials")
            },
            "slipped_chinese_words": int(slip_flags.size),
            "slipped_chinese_typed_as_english": float(slip_flags.mean()),
            "english_words": int(en_flags.size),
            "english_typed_as_english": float(en_flags.mean()),
            "english_parses_share": float(en_parses.mean()),
            "english_that_parse_typed_as_english": float(en_flags[en_parses].mean()),
            "english_that_do_not_parse_typed_as_english": float(en_flags[~en_parses].mean()),
        }
    hand_flags = english_share(*hand_scored, t_parses, t_other)
    result["hand_list"] = {
        "words": len(hand),
        "typed_as_english": float(hand_flags.mean()),
        "stay_chinese": [w for w, f in zip(hand, hand_flags) if not f],
    }
    out = HERE / "results.json"
    out.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
