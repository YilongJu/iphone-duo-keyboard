"""Checks the helpers of rules.py on small hand-made inputs. Reads no benchmark case.

Usage, from the worktree root:
    PYTHONUTF8=1 uv run --with numpy python scripts/auto-language/detectors/rules_check.py
"""
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts" / "typing-evaluation"))
sys.dont_write_bytecode = True

import keyboard_noise  # noqa: E402

from detectors import rules  # noqa: E402

failures = []


def check(condition: bool, message: str) -> None:
    print(("ok    " if condition else "FAIL  ") + message)
    if not condition:
        failures.append(message)


# The layout copy in rules.py must match keyboard_noise.py.
check(rules.NEIGHBORS == {letter: "".join(neighbors) for letter, neighbors in keyboard_noise.NEIGHBORS.items()},
      "rules.NEIGHBORS equals keyboard_noise.NEIGHBORS")

# Every slip that keyboard_noise makes from a word must list the word among its slip sources,
# and must sit among the one-slip variants of the word.
rng = random.Random(7)
words = ["the", "you", "mary", "tom", "dianhua", "shi", "zhuang", "a", "he"]
missing_sources, missing_variants = [], []
for word in words:
    for name, operator in keyboard_noise.LETTER_OPERATORS.items():
        for _ in range(40):
            typed = operator(word, rng)
            if typed is None or typed == word:
                continue
            if word not in set(rules.slip_sources(typed)):
                missing_sources.append((word, name, typed))
            if typed not in rules.one_slip_variants(word):
                missing_variants.append((word, name, typed))
check(not missing_sources, f"slip_sources finds the word behind every keyboard_noise slip {missing_sources[:5]}")
check(not missing_variants, f"one_slip_variants holds every keyboard_noise slip {missing_variants[:5]}")
check("hus" in rules.one_slip_variants("hua"), "'hus' is one slip from 'hua' (a and s are neighbors)")
check("hux" not in rules.one_slip_variants("hua"), "'hux' is not one slip from 'hua' (a and x are not neighbors)")

# Initials
check(rules.RulesDetector.initials_count("shc") == 2, "'shc' stands for 2 syllables (sh, c)")
check(rules.RulesDetector.initials_count("wsm") == 3, "'wsm' stands for 3 syllables")
check(rules.RulesDetector.initials_count("zhch") == 2, "'zhch' stands for 2 syllables")
check(rules.RulesDetector.initials_count("dhi") == 0, "'dhi' is not a string of initials (i starts no syllable)")
check(rules.RulesDetector.initials_count("eh") == 2, "'eh' is a string of initials (e starts a syllable)")

# Slip parse cost
detector = rules.RulesE()
detector.fit([])
check(detector.slip_parse_cost("dianhua", open_end=False) == 0, "'dianhua' parses with no slip")
check(detector.slip_parse_cost("dianhus", open_end=False) == 1, "'dianhus' parses after one slip")
check(detector.slip_parse_cost("dianhuass", open_end=False) <= 2, "'dianhuass' parses after at most two slips")
check(detector.slip_parse_cost("dianh", open_end=True) == 0, "open 'dianh' parses with no slip")
check(detector.slip_parse_cost("dianh", open_end=False) >= 1, "closed 'dianh' needs a slip")
check(detector.longest_parsing_prefix("dianhus", open_end=False) == 6, "closed: the longest parsing prefix of 'dianhus' is 'dianhu'")
check(detector.longest_parsing_prefix("dianhus", open_end=True) == 7, "open: all of 'dianhus' may start Pinyin ('s' starts 'shi')")
check(detector.longest_parsing_prefix("tom", open_end=True) == 2, "open: the longest parsing prefix of 'tom' is 'to'")

# Purity: the same prefix gets the same p, in any call order.
first = [detector.p_chinese(prefix) for prefix in ("he ", "woxiang", "tm ", "dh ", "dianhus ")]
fresh = rules.RulesE()
fresh.fit([])
second = [fresh.p_chinese(prefix) for prefix in ("dianhus ", "dh ", "tm ", "woxiang", "he ")][::-1]
check(first == second, "p_chinese gives the same number in any call order")
check(all(0.0 < p < 1.0 for p in first), "p stays strictly between 0 and 1")
check(detector.p_chinese("woxiangmaiyigeshouji ") > detector.p_chinese("he "), "a long Pinyin clause scores above 'he'")

print(f"\n{len(failures)} failures")
sys.exit(1 if failures else 0)
