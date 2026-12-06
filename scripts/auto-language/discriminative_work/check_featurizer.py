"""Checks that the incremental features used in training equal the per-prefix features used by
p_chinese(), and that min_skips() agrees with benchmark.parses_as_pinyin() on dev first segments."""
import random

import tune_common as common  # noqa: F401  (sets sys.path)
import benchmark
from detectors import discriminative as D

cases = benchmark.load_cases("dev")
random.seed(7)
sample = random.sample(cases, 400)
for use_words in (False, True):
    featurizer = D.PrefixFeaturizer(16, 5, use_words)
    for case in sample:
        stream = case["stream"]
        rows = featurizer.stream_sparse_ids(stream)
        assert len(rows) == len(stream)
        for k, row in enumerate(rows, start=1):
            if row != featurizer.sparse_ids(stream[:k]):
                raise SystemExit(f"mismatch at {case['id']} k={k}: {stream[:k]!r}")
print("incremental sparse features equal per-prefix features on 400 streams")

disagree = 0
for case in cases:
    segment = case["first_segment"]
    for open_end in (False, True):
        parses = benchmark.parses_as_pinyin(segment, open_end)
        skips = D.min_skips(segment, open_end)
        if parses != (skips == 0):
            disagree += 1
            if disagree <= 10:
                print(f"  disagree: {segment!r} open_end={open_end} parses={parses} skips={skips}")
print(f"min_skips == 0 disagrees with parses_as_pinyin on {disagree} of {2 * len(cases)} first segments")
print("examples:", [(s, D.min_skips(s, False)) for s in ("dianhus", "the", "hhe", "jtrm", "woxiangmaiyigeshouji", "xi'an", "you")])
