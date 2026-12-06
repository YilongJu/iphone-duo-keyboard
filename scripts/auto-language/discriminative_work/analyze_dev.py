"""Looks at the dev half only: how often each first segment appears per language, and the best
AUC at the first space that a lookup on the first segment could reach (in-sample, so an upper
bound for any method that sees only the first segment)."""
import collections
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import benchmark  # noqa: E402

cases = benchmark.load_cases("dev")
by_segment = collections.defaultdict(lambda: [0, 0])
for case in cases:
    segment = case["first_segment"] + (" " if " " in case["stream"] else "")
    by_segment[segment][case["language"] == "zh"] += 1

n_en = sum(1 for c in cases if c["language"] == "en")
n_zh = len(cases) - n_en
print(f"dev streams: en {n_en}, zh {n_zh}, distinct first-space prefixes {len(by_segment)}")
shared = {s: v for s, v in by_segment.items() if v[0] and v[1]}
print(f"first-space prefixes seen in both languages: {len(shared)}, streams en {sum(v[0] for v in shared.values())}, zh {sum(v[1] for v in shared.values())}")
for segment, (en, zh) in sorted(shared.items(), key=lambda item: -sum(item[1]))[:40]:
    print(f"  {segment!r:14s} en {en:4d} zh {zh:4d}")

# Lookup upper bound: score = zh share of the prefix (in-sample).
import numpy as np  # noqa: E402
scores_en, scores_zh = [], []
for case in cases:
    segment = case["first_segment"] + (" " if " " in case["stream"] else "")
    en, zh = by_segment[segment]
    (scores_zh if case["language"] == "zh" else scores_en).append(zh / (en + zh))
scores_en, scores_zh = np.array(scores_en), np.array(scores_zh)
order = np.sort(scores_en)[::-1]
for target in (0.005, 0.01, 0.02):
    allowed = int(target * n_en)
    threshold = np.nextafter(order[allowed], np.inf)
    print(f"in-sample lookup: target {target:.1%}: recall {np.mean(scores_zh >= threshold):.3f}, false switches {np.mean(scores_en >= threshold):.4f}")

print("\nEnglish first segments, most common:")
counter = collections.Counter(c["first_segment"] for c in cases if c["language"] == "en")
print(counter.most_common(60))
print("\nChinese first segments of length <= 4, most common:")
counter = collections.Counter(c["first_segment"] for c in cases if c["language"] == "zh" and len(c["first_segment"]) <= 4)
print(counter.most_common(60))
print("\nfirst segment length by category (quantiles 10/50/90):")
for category in dict.fromkeys(c["category"] for c in cases):
    lengths = [len(c["first_segment"]) for c in cases if c["category"] == category]
    print(f"  {category:16s} {np.percentile(lengths, [10, 50, 90])}  max {max(lengths)}")
print("\nEnglish first segments longer than 12 letters:", [c["first_segment"] for c in cases if c["language"] == "en" and len(c["first_segment"]) > 12][:30])
print("\nsources by category:")
for category in dict.fromkeys(c["category"] for c in cases):
    sources = collections.Counter(c["source"].split(":")[0] for c in cases if c["category"] == category)
    print(f"  {category}: {sources.most_common(5)}")
print("\nslip kinds of en_tatoeba_slip first segments, examples:")
for c in [c for c in cases if c["category"] == "en_tatoeba_slip"][:15]:
    print(f"  {c['detail']:22s} {c['first_segment']!r}  parses={c['first_segment_parses_as_pinyin']}")
