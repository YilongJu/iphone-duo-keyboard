"""Group the small Hub models from discover.py so original pretrained models stand out.

Usage: uv run python -I analyze.py <out_dir>
"""
import collections
import json
import sys

out_dir = sys.argv[1]
rows = json.load(open(out_dir + "/hub_small.json", encoding="utf-8"))
sys.stdout.reconfigure(encoding="utf-8")


def base_of(r):
    b = [t[len("base_model:"):] for t in r["tags"] if t.startswith("base_model:") and t.count(":") == 1]
    return b[0] if b else None


# 1. Counts by model_type.
by_type = collections.Counter(r["model_type"] for r in rows)
print("== model_type counts (small, 5M-700M) ==")
for k, v in by_type.most_common(60):
    print(f"{v:6d} {k}")

# 2. Models with no base_model tag (likely original or untagged), sorted by downloads.
print("\n== no base_model tag, downloads >= 20, by downloads ==")
orig = [r for r in rows if base_of(r) is None and (r["downloads"] or 0) >= 20]
orig.sort(key=lambda r: -(r["downloads"] or 0))
for r in orig[:400]:
    print(f'{(r["downloads"] or 0):9d} {r["params"]/1e6:7.1f}M {str(r["model_type"]):18s} {r["createdAt"][:10]} {r["id"]}')

# 3. Most common base models among the fine-tunes.
print("\n== most common base_model among small models ==")
bases = collections.Counter(base_of(r) for r in rows if base_of(r))
for k, v in bases.most_common(80):
    print(f"{v:6d} {k}")
