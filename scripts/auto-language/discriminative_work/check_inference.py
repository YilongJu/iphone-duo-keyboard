"""Checks that p_chinese() of the tree model and the GRU gives the same logits as the batch
paths the tuning scripts use. Trains small models on 2,000 dev streams so the check is quick.

1. Tree model: DiscriminativeGBDTLexicon.logit(prefix) against booster.predict on the training
   matrix rows of the same prefixes.
2. GRU: the numpy step loop of DiscriminativeGRU against the torch module with float16-rounded
   weights, and the cached path against the from-scratch path.
"""
import random

import numpy as np

import tune_common as common  # noqa: F401  (sets sys.path)
import benchmark
from detectors import discriminative as D
import tune_gru

cases = benchmark.load_cases("dev")
random.seed(11)
subset = random.sample(cases, 2000)
probe = subset[:60]

# 1. Tree model
tree = D.DiscriminativeGBDTLexicon()
tree.settings = dict(tree.settings, max_rounds=30)
tree.fit(subset)
matrix, _, _, ranges = D.training_rows(tree.featurizer, probe, 4.0)
batch = tree.booster.predict(matrix, raw_score=True, num_iteration=tree.rounds)
single = []
for case in probe:
    stream = case["stream"][:D.training_length(case["stream"])]
    single.extend(tree.logit(stream[:k]) for k in range(1, len(stream) + 1))
difference = np.max(np.abs(np.array(single) - batch))
print(f"tree model: {len(single)} prefixes, largest logit difference {difference:.2e}")
assert difference < 1e-9, "p_chinese of the tree model differs from the batch path"

# 2. GRU
gru = D.DiscriminativeGRU()
settings = dict(gru.settings, max_epochs=2)
gru.settings = settings
module, _, _ = D.train_gru(subset, settings)
gru.load_module(module)
batch_logits = tune_gru.batch_logits(module, probe, settings)
largest = 0.0
for case in probe:
    stream = case["stream"]
    numpy_logits = np.array([gru.logit(stream[:k]) for k in range(1, len(stream) + 1)])
    largest = max(largest, float(np.max(np.abs(numpy_logits[:len(batch_logits[case['id']])] - batch_logits[case["id"]]))))
    # Cached step against from scratch: the numbers must be equal, bit for bit.
    for k in (2, len(stream) // 2, len(stream)):
        if k < 2:
            continue
        gru.logit(stream[:k - 1])          # leaves the state of stream[:k-1] in the cache
        assert gru.cache_prefix == stream[:k - 1]
        cached = gru.logit(stream[:k])     # one step from the cached state
        gru.cache_prefix, gru.cache_state = "#", np.zeros(gru.hidden)
        fresh = gru.logit(stream[:k])      # every step from the start
        assert cached == fresh, f"{case['id']} k={k}: cached {cached!r} differs from fresh {fresh!r}"
print(f"GRU: numpy against torch, largest logit difference {largest:.2e}")
assert largest < 1e-4, "numpy GRU differs from the torch module"
print("all inference checks pass")
