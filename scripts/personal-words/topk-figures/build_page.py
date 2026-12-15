"""Builds the top-k accuracy page: curves of top-1 to top-5 accuracy for each ranking method, in
Chinese (candidate list while typing pinyin) and English (prediction strip after 1 or 2 letters).

Inputs (stage A simulation, dev split):
    build/personal-words/bench_zh/results/topk-methods.json   (replay.py settings/topk-methods.json)
    build/personal-words/bench_zh/results/topk-winner.json    (replay.py settings/topk-winner.json)
    build/personal-words/bench_en/results/sweep-topk-methods.json (sweep.py settings/topk-methods.jsonl)
Output: build/personal-words/topk-figures/index.html

Usage: python scripts/personal-words/topk-figures/build_page.py
"""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
ZH = ROOT / "build/personal-words/bench_zh/results"
EN = ROOT / "build/personal-words/bench_en/results"
OUT = ROOT / "build/personal-words/topk-figures"
TEMPLATE = Path(__file__).with_name("template.html")
K = [1, 2, 3, 4, 5]

ZH_SHIPPED = "mdi-minuses1-c2000-mu=3000.0-cap=4.0"
EN_SHIPPED = "count g0.75 k3 t1 minuses2 capacity2000"

# name in the results -> (label, role). Role picks the line style: base, ref, a, b, ship.
ZH_METHODS = [
    ("no-memory", "Engine only, learns nothing", "ref"),
    ("baseline", "Pinyin memory only (before build 93)", "base"),
    ("count-g0.5-cap1-minuses1", "Word counts, count formula", "a"),
    ("mdi-mu1000-cap2-minuses1", "Word counts, blended formula, μ 1000, cap 2", "b"),
    (ZH_SHIPPED, "Word counts, blended formula, μ 3000, cap 4 (build 93)", "ship"),
]
EN_METHODS = [
    ("baseline", "No word counts (before build 93)", "base"),
    ("count g0.5 k3 t0.5", "Word counts, count formula, γ 0.5", "a"),
    ("mdi g0.5 mu100", "Word counts, blended formula, γ 0.5, μ 100", "b"),
    (EN_SHIPPED, "Word counts, count formula, γ 0.75 (build 93)", "ship"),
]


def zh_data() -> dict:
    settings = {}
    for name in ("topk-methods.json", "topk-winner.json"):
        report = json.loads((ZH / name).read_text(encoding="utf-8"))
        for key, entry in report["settings"].items():
            if key in settings and key == "baseline":
                if settings[key]["pooled"]["top_k_accuracy"] != entry["pooled"]["top_k_accuracy"]:
                    raise SystemExit("the two Chinese runs give different baselines")
            settings[key] = entry
        persons = len(report["persons"])
        units = report["settings"]["baseline"]["pooled"]["units"]
    lines = []
    for key, label, role in ZH_METHODS:
        entry = settings[key]
        pooled = entry["pooled"]["top_k_accuracy"]
        per = entry["persons"]
        base = settings["baseline"]["persons"]
        better = [sum(per[p]["top_k_accuracy"][str(k)] > base[p]["top_k_accuracy"][str(k)] for p in per) for k in K]
        worse = [sum(per[p]["top_k_accuracy"][str(k)] < base[p]["top_k_accuracy"][str(k)] for p in per) for k in K]
        lines.append({"label": label, "role": role, "y": [pooled[str(k)] for k in K], "better": better, "worse": worse})
    return {"persons": persons, "units": units, "lines": lines}


def en_data(letters: int) -> dict:
    report = json.loads((EN / "sweep-topk-methods.json").read_text(encoding="utf-8"))
    pooled = report["scopes"]["pooled"]
    per = report["per_person"]
    lines = []
    for key, label, role in EN_METHODS:
        y = [pooled[key][f"strip_k{k}j{letters}"] for k in K]
        better = [sum(per[p][key][f"strip_k{k}j{letters}"] > per[p]["baseline"][f"strip_k{k}j{letters}"] for p in per) for k in K]
        worse = [sum(per[p][key][f"strip_k{k}j{letters}"] < per[p]["baseline"][f"strip_k{k}j{letters}"] for p in per) for k in K]
        unsure = pooled[key]["strip_unsure"] / pooled[key]["strip_calls"]
        lines.append({"label": label, "role": role, "y": y, "better": better, "worse": worse, "unsure": unsure})
    return {"persons": len(per), "words": pooled["baseline"]["words"], "lines": lines}


def main() -> None:
    data = {"zh": zh_data(), "en1": en_data(1), "en2": en_data(2)}
    html = TEMPLATE.read_text(encoding="utf-8").replace("/*DATA*/null", json.dumps(data, ensure_ascii=False))
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "index.html").write_text(html, encoding="utf-8", newline="\n")
    (OUT / "data.json").write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
    print(OUT / "index.html")


if __name__ == "__main__":
    main()
