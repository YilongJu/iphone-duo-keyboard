"""Times one LightGBM p_chinese() call: the default predict, and predict with num_threads=1."""
import random
import time

import numpy as np
from scipy.sparse import csr_matrix

import tune_common as common  # noqa: F401  (sets sys.path)
import benchmark
from detectors import discriminative as D

cases = benchmark.load_cases("dev")
random.seed(3)
subset = random.sample(cases, 1500)
tree = D.DiscriminativeGBDT()
tree.settings = dict(tree.settings, max_rounds=200, patience=1000)
tree.fit(subset)
prefixes = [case["stream"][:k] for case in subset[:40] for k in range(1, len(case["stream"]) + 1)]


def row_of(prefix):
    ids = tree.featurizer.sparse_ids(prefix)
    dense = tree.featurizer.dense(prefix)
    nonzero = np.flatnonzero(dense)
    columns = np.concatenate([np.array(ids, dtype=np.int64), tree.base + nonzero])
    values = np.concatenate([np.ones(len(ids)), dense[nonzero]])
    return csr_matrix((values, columns, np.array([0, len(columns)])), shape=(1, tree.featurizer.width))


rows = [row_of(p) for p in prefixes]
for label, extra in (("default", {}), ("num_threads=1", {"num_threads": 1})):
    start = time.perf_counter()
    values = [tree.booster.predict(row, raw_score=True, num_iteration=tree.rounds, **extra)[0] for row in rows]
    print(f"{label}: {len(rows)} calls, {(time.perf_counter() - start) / len(rows) * 1e6:.0f} us per predict, rounds {tree.rounds}")
start = time.perf_counter()
for p in prefixes:
    row_of(p)
print(f"features only: {(time.perf_counter() - start) / len(prefixes) * 1e6:.0f} us per prefix")
