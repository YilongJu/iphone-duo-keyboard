"""Builds the machine-load series for the Chinese re-ranker report.

Reads build/zh-lm/monitor/load.csv (whole-machine CPU every 10 s) and
build/zh-lm/finetune/governor/governor.log (PAUSE and RESUME lines), and writes
build/zh-lm/report/load_series.json:
  minutes: one row per minute [minute offset from start, mean CPU %, highest CPU %]
  pauses:  [start minute, end minute] for every governor pause
  counts:  samples, samples over 85 %, samples over 85 % inside a pause
Window: from the governor START to the last benchmark job (the fine-tune phase).
"""
import csv
import json
import re
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
LOAD = ROOT / "build/zh-lm/monitor/load.csv"
GOV = ROOT / "build/zh-lm/finetune/governor/governor.log"
OUT = ROOT / "build/zh-lm/report/load_series.json"
START = datetime.fromisoformat(sys.argv[1])
END = datetime.fromisoformat(sys.argv[2])

rows = []
with LOAD.open() as f:
    for r in csv.DictReader(f):
        t = datetime.fromisoformat(r["time"])
        if START <= t <= END:
            rows.append((t, float(r["cpu_percent"])))
if not rows:
    raise SystemExit("no load rows in the window")

pauses, open_at = [], None
stamp = re.compile(r"(\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}:\d{2})")
for line in GOV.read_text(encoding="utf-8").splitlines():
    m = stamp.search(line)
    if not m:
        continue
    t = datetime.fromisoformat(m.group(1).replace(" ", "T"))
    if not (START <= t <= END):
        continue
    if "PAUSE" in line and open_at is None:
        open_at = t
    elif "RESUME" in line and open_at is not None:
        pauses.append((open_at, t))
        open_at = None
if open_at is not None:
    raise SystemExit(f"a pause opened at {open_at} has no RESUME in the window")

def minute(t):
    return (t - START).total_seconds() / 60

buckets = {}
for t, c in rows:
    buckets.setdefault(int(minute(t)), []).append(c)
minutes = [[k, round(sum(v) / len(v), 1), round(max(v), 1)] for k, v in sorted(buckets.items())]

over = [(t, c) for t, c in rows if c > 85]
inside = [x for x in over if any(a <= x[0] <= b for a, b in pauses)]
OUT.parent.mkdir(parents=True, exist_ok=True)
json.dump({
    "start": START.isoformat(), "end": END.isoformat(),
    "minutes": minutes,
    "pauses": [[round(minute(a), 2), round(minute(b), 2)] for a, b in pauses],
    "counts": {"samples": len(rows), "over_85": len(over), "over_85_in_pause": len(inside),
               "pause_seconds": round(sum((b - a).total_seconds() for a, b in pauses)),
               "mean": round(sum(c for _, c in rows) / len(rows), 1)},
}, OUT.open("w"), indent=0)
print(json.load(OUT.open())["counts"], len(pauses), "pauses", len(minutes), "minutes")
