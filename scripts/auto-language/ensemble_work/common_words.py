"""The most frequent first words of the hard subsets, and how close each method puts them to the switch.

For each first word, the script reports per method the "English share at or above": the share of all
dev English streams whose first-space p is at or above the word's highest first-space p. The 1%
threshold switches about 1% of dev English streams. So a word with a share of 1.2% sits just
below the switch, and a word with a share of 20% sits far below it. For a Chinese first word,
the script reports the same share for the word's lowest first-space p: below 1% means the word
switches.

Dev half only.

Usage, from the worktree root:
    PYTHONUTF8=1 uv run --with numpy python scripts/auto-language/ensemble_work/common_words.py method [method ...]
"""
import sys
from collections import Counter, defaultdict

import numpy as np

import common

TOP = 12
GROUPS = [("en_first_segment_parses_as_pinyin", "en"), ("zh_word_commit", "zh")]


def main():
    methods = sys.argv[1:]
    if not methods:
        raise SystemExit(__doc__)
    cases, halves, _ = common.load_half("dev", methods)
    english_rows = np.flatnonzero(~halves[methods[0]].is_chinese)
    rows = []
    for group, language in GROUPS:
        mask = halves[methods[0]].groups[group]
        heads = Counter(cases[index]["first_segment"] for index in np.flatnonzero(mask))
        members = defaultdict(list)
        for index in np.flatnonzero(mask):
            members[cases[index]["first_segment"]].append(index)
        print(f"\n== {group}: the {TOP} most frequent first words (dev)")
        print(f"   {'word':10s} {'streams':>7s}  " + "  ".join(f"{name[:22]:>22s}" for name in methods))
        for head, count in heads.most_common(TOP):
            cells = []
            for name in methods:
                half = halves[name]
                english = half.scores["first_space"][english_rows]
                values = half.scores["first_space"][members[head]]
                p = values.max() if language == "en" else values.min()
                share = float(np.mean(english >= p))
                cells.append(f"{100 * share:21.2f}%")
                rows.append([group, head, count, name, share])
            print(f"   {head:10s} {count:7d}  " + "  ".join(cells))
    common.write_tsv(common.OUT_DIR / "common_words.tsv", ["group", "first_segment", "dev_streams", "method", "english_share_at_or_above"], rows)
    print(f"\nwrote {common.OUT_DIR / 'common_words.tsv'}")


if __name__ == "__main__":
    main()
