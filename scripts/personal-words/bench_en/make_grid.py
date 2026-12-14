"""Writes a settings grid for sweep.py, with every field of every setting written out.

Each line holds every field of store.Settings (scripts/personal-words/store/store.py) under
"store", plus "personal_weight" and "prediction_weight". sweep.py refuses a line with a field
left out, so the placeholder values of store.Settings never enter a result unseen.

Grids:
    pilot   about 35 settings: one dimension at a time around count g1 k1, a small count
            gamma x kappa grid, and a small mdi gamma x mu grid.
    dev     52 settings for the full development sweep: a count grid of gamma x kappa x
            typed_increment, one dimension at a time around the pilot's centre, and an mdi grid.

Usage:
    python3 make_grid.py pilot settings/pilot.jsonl
"""
from __future__ import annotations

import argparse
import dataclasses
import itertools
import json
from pathlib import Path

import sim
from sim import personal_store

# The centre of the one-at-a-time lines. The values are the store.Settings placeholders, written
# here so that a change of the placeholders does not change the grid.
CENTRE_STORE = {
    "mode": "count", "gamma": 1.0, "mu": 100.0, "kappa": 1.0, "gamma_pair": 1.0, "kappa_pair": 1.0,
    "lambda": 0.1, "beta": 0.5, "half_life": 2000.0, "min_uses": 2, "cap": 5.0, "capacity": 20000,
    "pick_increment": 1.0, "default_increment": 0.5, "typed_increment": 1.0, "corrected_increment": 0.5,
}
CENTRE_TOP = {"personal_weight": 0.0, "prediction_weight": 1.0}


def store_field_names() -> list[str]:
    return ["lambda" if f.name == "lambda_" else f.name for f in dataclasses.fields(personal_store.Settings)]


def number(x: float) -> str:
    return f"{x:g}"


def setting(name: str, store_changes: dict | None = None, top_changes: dict | None = None) -> dict:
    store = dict(CENTRE_STORE, **(store_changes or {}))
    top = dict(CENTRE_TOP, **(top_changes or {}))
    if sorted(store) != sorted(store_field_names()):
        raise SystemExit(f"setting {name}: the store fields do not match store.Settings")
    sim.store_settings(store).validate()
    return {"name": name, "store": store, **top}


def one_at_a_time(store_lines: dict, top_lines: dict) -> list[dict]:
    out = [setting("count g1 k1")]
    for field, values in store_lines.items():
        for value in values:
            out.append(setting(f"count g1 k1 {field}={number(value)}", {field: value}))
    for field, values in top_lines.items():
        for value in values:
            out.append(setting(f"count g1 k1 {field}={number(value)}", None, {field: value}))
    return out


def pilot() -> list[dict]:
    out = [{"name": "baseline", "store": None}]
    out += one_at_a_time(
        {"gamma_pair": [0.0, 0.5, 2.0], "kappa_pair": [3.0], "min_uses": [1, 3], "half_life": [0.0, 500.0, 8000.0],
         "cap": [1.0, 2.0, 10.0], "typed_increment": [0.5], "corrected_increment": [1.0], "pick_increment": [2.0]},
        {"personal_weight": [0.5, 1.0], "prediction_weight": [0.0, 0.5, 2.0]})
    for gamma, kappa in itertools.product([0.5, 1.0, 2.0], [0.5, 1.0, 3.0]):
        if (gamma, kappa) != (1.0, 1.0):
            out.append(setting(f"count g{number(gamma)} k{number(kappa)}", {"gamma": gamma, "kappa": kappa}))
    for gamma, mu in itertools.product([0.5, 1.0], [10.0, 100.0, 1000.0]):
        out.append(setting(f"mdi g{number(gamma)} mu{number(mu)}", {"mode": "mdi", "gamma": gamma, "mu": mu}))
    return out


# The centre of the development sweep, from the pilot (results/sweep-pilot.md): a weaker word
# value than count g1 k1, and half the increment for a word typed right.
DEV_CENTRE = {"gamma": 0.5, "kappa": 3.0, "typed_increment": 0.5}
DEV_CENTRE_NAME = "count g0.5 k3 t0.5"


def dev() -> list[dict]:
    out = [{"name": "baseline", "store": None}, setting("count g1 k1")]
    # Count mode: word strength x kappa x increment of a word typed right.
    for gamma, kappa, typed in itertools.product([0.25, 0.5, 0.75, 1.0], [1.0, 3.0, 10.0], [0.5, 1.0]):
        out.append(setting(f"count g{number(gamma)} k{number(kappa)} t{number(typed)}",
                           {"gamma": gamma, "kappa": kappa, "typed_increment": typed}))
    # One dimension at a time around the centre (the centre itself is in the grid above).
    store_lines = {"half_life": [0.0, 500.0, 1000.0, 8000.0], "cap": [0.5, 1.0, 2.0], "min_uses": [1, 3],
                   "gamma_pair": [0.0, 0.5, 2.0], "kappa_pair": [3.0], "corrected_increment": [0.25, 1.0],
                   "pick_increment": [2.0]}
    for field, values in store_lines.items():
        for value in values:
            out.append(setting(f"{DEV_CENTRE_NAME} {field}={number(value)}", dict(DEV_CENTRE, **{field: value})))
    for field, values in {"personal_weight": [0.5], "prediction_weight": [0.5, 2.0, 4.0]}.items():
        for value in values:
            out.append(setting(f"{DEV_CENTRE_NAME} {field}={number(value)}", DEV_CENTRE, {field: value}))
    # Mdi mode, for the comparison of the two value formulas.
    for gamma, mu in itertools.product([0.25, 0.5], [100.0, 1000.0, 10000.0]):
        out.append(setting(f"mdi g{number(gamma)} mu{number(mu)}", {"mode": "mdi", "gamma": gamma, "mu": mu}))
    return out


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("grid", choices=["pilot", "dev"])
    parser.add_argument("out", type=Path)
    arguments = parser.parse_args()
    lines = {"pilot": pilot, "dev": dev}[arguments.grid]()
    names = [s["name"] for s in lines]
    if len(set(names)) != len(names):
        raise SystemExit("two settings share a name")
    arguments.out.write_text("".join(json.dumps(s) + "\n" for s in lines), encoding="utf-8")
    print(f"{len(lines)} settings -> {arguments.out}")


if __name__ == "__main__":
    main()
