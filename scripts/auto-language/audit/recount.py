"""Independent recount of the auto language benchmark numbers.

The script reads cases/<split>.jsonl and predictions/<method>.<split>.tsv directly. The script
imports neither score.py nor benchmark.py, so a bug in either one cannot hide here.

For each method the script computes, on dev and on test:
- ROC AUC at the first space, by counting Chinese-English pairs with a sorted search (ties count half);
- the dev threshold for each English false-switch target, and the Pinyin recall and English
  false-switch rate at that threshold on each half;
- the same at k = 3;
- the two-step policy (early switch at the 0.5% early threshold, else the 1% first-space threshold);
- the first-space rate of every category at the 1% threshold.
The script then compares each number with results/<method>.json, and the test numbers of the
best variant of each family with the authors' written claims (CLAIMS below).

Threshold rule, stated in my own words: at a target share t of n dev English streams, at most
floor(t * n) English streams may switch. Let v be the (floor(t * n) + 1)-th highest dev English
score. A stream switches when its p is strictly above v. With floats, "p > v" equals score.py's
"p >= nextafter(v)".

Usage, from the worktree root:
    PYTHONUTF8=1 uv run --with numpy --with scikit-learn python scripts/auto-language/audit/recount.py
    PYTHONUTF8=1 uv run --with numpy --with scikit-learn python scripts/auto-language/audit/recount.py rules_g_chinese_words
"""
import json
import math
import sys
from fractions import Fraction
from pathlib import Path

import numpy as np

AUDIT = Path(__file__).resolve().parent
ROOT = AUDIT.parent
CASES = ROOT / "cases"
PREDICTIONS = ROOT / "predictions"
RESULTS = ROOT / "results"

# Exact fractions, so floor(t * n) has no rounding error.
TARGETS = {"0.5%": Fraction(5, 1000), "1%": Fraction(1, 100), "2%": Fraction(2, 100)}

BEST = ["rules_g_chinese_words", "lexicon_bayes", "char_ngram_n4_aug", "discriminative_gbdt_lex", "engine_native_mixed"]

# The test numbers each family's author wrote in the task text, in percent (AUC as a fraction).
# None marks a number the author did not state. "digits" is the precision the author used.
CLAIMS = {
    "rules_g_chinese_words": dict(auc=0.995, recall=95.9, fs=1.2, k3_recall=30.9, k3_fs=1.0,
                                  policy_recall=96.2, policy_fs=1.4, letters_median=5, dev_recall=96.7, dev_fs=1.0),
    "lexicon_bayes": dict(auc=0.999, recall=98.0, fs=1.2, k3_recall=73.7, k3_fs=0.9,
                          policy_recall=98.0, policy_fs=1.4, letters_median=4, dev_recall=98.0, dev_fs=1.0),
    "char_ngram_n4_aug": dict(auc=0.998, recall=98.1, fs=1.1, k3_recall=72.8, k3_fs=0.8,
                              policy_recall=98.1, policy_fs=1.3, letters_median=4, dev_recall=98.0, dev_fs=1.0),
    "discriminative_gbdt_lex": dict(auc=0.9985, auc_digits=4, recall=97.9, fs=1.1, k3_recall=82.5, k3_fs=1.0,
                                    policy_recall=98.1, policy_fs=1.25, policy_fs_digits=2, letters_median=3,
                                    dev_recall=98.3, dev_fs=1.0),
    "engine_native_mixed": dict(auc=0.993, recall=93.2, fs=1.1, k3_recall=24.1, k3_fs=None,
                                policy_recall=93.6, policy_fs=1.6, letters_median=5, dev_recall=93.8, dev_fs=1.0),
}


# ---- Reading ----

def read_cases(split):
    rows = [json.loads(line) for line in (CASES / f"{split}.jsonl").open(encoding="utf-8")]
    for row in rows:
        expected = "zh" if row["category"].startswith("zh_") else "en"
        if row["language"] != expected:
            raise SystemExit(f"{row['id']}: category {row['category']} but language {row['language']}")
    return rows


def first_space_length(stream):
    """Length of the prefix that ends with the first space; the stream length without a space."""
    for index, character in enumerate(stream):
        if character == " ":
            return index + 1
    return len(stream)


def read_predictions(method, split, cases):
    """Every p of every prefix, as a list per stream. Stops on a missing, repeated or unknown line."""
    lengths = {case["id"]: len(case["stream"]) for case in cases}
    table = {case_id: [None] * length for case_id, length in lengths.items()}
    lines = 0
    with (PREDICTIONS / f"{method}.{split}.tsv").open(encoding="utf-8") as handle:
        for line in handle:
            case_id, k_text, p_text = line.rstrip("\n").split("\t")
            k = int(k_text)
            slots = table[case_id]  # KeyError on an unknown id
            if not 1 <= k <= len(slots):
                raise SystemExit(f"{method}.{split}: k={k} outside {case_id}")
            if slots[k - 1] is not None:
                raise SystemExit(f"{method}.{split}: repeated {case_id} k={k}")
            p = float(p_text)
            if not (0.0 <= p <= 1.0):
                raise SystemExit(f"{method}.{split}: p={p_text} for {case_id} k={k}")
            slots[k - 1] = p
            lines += 1
    for case_id, slots in table.items():
        if any(value is None for value in slots):
            raise SystemExit(f"{method}.{split}: {case_id} lacks a line")
    meta = json.loads((PREDICTIONS / f"{method}.{split}.meta.json").read_text(encoding="utf-8"))
    if meta.get("calls") != lines:
        raise SystemExit(f"{method}.{split}: meta calls {meta.get('calls')} but {lines} lines")
    return table


class Half:
    def __init__(self, cases, table):
        self.cases = cases
        self.zh = np.array([case["language"] == "zh" for case in cases])
        self.category = np.array([case["category"] for case in cases])
        self.p = [table[case["id"]] for case in cases]
        self.fs_len = np.array([first_space_length(case["stream"]) for case in cases])
        self.first_segment_len = np.array([len(case["stream"].split(" ")[0]) for case in cases])
        self.at_first_space = np.array([values[length - 1] for values, length in zip(self.p, self.fs_len)])
        self.early_max = np.array([max(values[:length - 1]) if length > 1 else -math.inf
                                   for values, length in zip(self.p, self.fs_len)])

    def at_k(self, k):
        """Scores at prefix length k and the mask of streams with at least k characters."""
        mask = np.array([len(values) >= k for values in self.p])
        values = np.array([values[k - 1] if len(values) >= k else np.nan for values in self.p])
        return values, mask


# ---- Measures ----

def pair_auc(chinese, english):
    """P(Chinese score > English score) + 0.5 P(equal), by sorted search over the English scores."""
    english_sorted = np.sort(english)
    below = np.searchsorted(english_sorted, chinese, side="left")
    not_above = np.searchsorted(english_sorted, chinese, side="right")
    return float((below.sum() + 0.5 * (not_above - below).sum()) / (chinese.size * english.size))


def cut_value(english, target):
    """The (floor(target * n) + 1)-th highest English score. Switch when p > this value."""
    allowed = (target * len(english)).numerator // (target * len(english)).denominator
    if allowed >= len(english):
        raise SystemExit("target lets every English stream switch")
    return float(np.sort(english)[::-1][allowed]), allowed


def rate_above(values, cut):
    return float(np.mean(values > cut)) if values.size else None


def recount(method):
    dev = Half(dev_cases, read_predictions(method, "dev", dev_cases))
    test = Half(test_cases, read_predictions(method, "test", test_cases))
    out = {"method": method}
    # First-space cut values from dev English only.
    cuts = {}
    for key, target in TARGETS.items():
        value, allowed = cut_value(dev.at_first_space[~dev.zh], target)
        cuts[key] = value
        # The rule itself: at most `allowed` switch, and one more would switch at p >= value.
        assert np.sum(dev.at_first_space[~dev.zh] > value) <= allowed < np.sum(dev.at_first_space[~dev.zh] >= value)
    k3_dev, k3_dev_mask = dev.at_k(3)
    k3_cut, _ = cut_value(k3_dev[k3_dev_mask & ~dev.zh], TARGETS["1%"])
    early_cut, _ = cut_value(dev.early_max[~dev.zh], TARGETS["0.5%"])
    for name, half in (("dev", dev), ("test", test)):
        zh, en = half.at_first_space[half.zh], half.at_first_space[~half.zh]
        row = {"auc": pair_auc(zh, en), "n_zh": int(zh.size), "n_en": int(en.size)}
        for key in TARGETS:
            row[f"recall_{key}"] = rate_above(zh, cuts[key])
            row[f"fs_{key}"] = rate_above(en, cuts[key])
        row["recall_p0.5"] = float(np.mean(zh >= 0.5))
        row["fs_p0.5"] = float(np.mean(en >= 0.5))
        k3, k3_mask = half.at_k(3)
        row["k3_recall"] = rate_above(k3[k3_mask & half.zh], k3_cut)
        row["k3_fs"] = rate_above(k3[k3_mask & ~half.zh], k3_cut)
        row["k3_auc"] = pair_auc(k3[k3_mask & half.zh], k3[k3_mask & ~half.zh])
        early = half.early_max > early_cut
        switched = early | (half.at_first_space > cuts["1%"])
        letters = []
        for index in np.flatnonzero(switched & half.zh):
            if early[index]:
                letters.append(next(k for k, value in enumerate(half.p[index], start=1) if value > early_cut))
            else:
                letters.append(int(half.first_segment_len[index]))
        letters.sort()
        row["policy_recall"] = float(switched[half.zh].mean())
        row["policy_fs"] = float(switched[~half.zh].mean())
        row["policy_early_fs"] = float(early[~half.zh].mean())
        row["letters_median"] = float(np.median(letters)) if letters else None
        row["letters_p90"] = float(np.percentile(letters, 90)) if letters else None
        row["categories"] = {category: rate_above(half.at_first_space[half.category == category], cuts["1%"])
                             for category in sorted(set(half.category))}
        # Diagnostic only, never a headline: recall when the 1% cut is set on this half itself.
        own_cut, _ = cut_value(en, TARGETS["1%"])
        row["recall_own_1%"] = rate_above(zh, own_cut)
        out[name] = row
    out["cuts"] = {"first_space": cuts, "k3_1%": k3_cut, "early_0.5%": early_cut}
    out["_halves"] = (dev, test)
    return out


def compare_with_results(mine):
    """Largest absolute difference between my numbers and results/<method>.json."""
    stored = json.loads((RESULTS / f"{mine['method']}.json").read_text(encoding="utf-8"))
    pairs = []
    for split in ("dev", "test"):
        half = stored[split]
        first = half["positions"]["first_space"]
        pairs += [(f"{split} auc", first["auc"], mine[split]["auc"])]
        for key in TARGETS:
            pairs += [(f"{split} recall {key}", first["targets"][key]["pinyin_recall"], mine[split][f"recall_{key}"]),
                      (f"{split} fs {key}", first["targets"][key]["english_false_switch"], mine[split][f"fs_{key}"])]
        pairs += [(f"{split} recall p0.5", first["fixed_0.5"]["pinyin_recall"], mine[split]["recall_p0.5"]),
                  (f"{split} fs p0.5", first["fixed_0.5"]["english_false_switch"], mine[split]["fs_p0.5"])]
        k3 = half["positions"]["3"]
        pairs += [(f"{split} k3 auc", k3["auc"], mine[split]["k3_auc"]),
                  (f"{split} k3 recall", k3["targets"]["1%"]["pinyin_recall"], mine[split]["k3_recall"]),
                  (f"{split} k3 fs", k3["targets"]["1%"]["english_false_switch"], mine[split]["k3_fs"])]
        policy = half["policy"]
        for key in ("pinyin_recall", "english_false_switch", "english_early_false_switch", "letters_median", "letters_p90"):
            mine_key = {"pinyin_recall": "policy_recall", "english_false_switch": "policy_fs",
                        "english_early_false_switch": "policy_early_fs"}.get(key, key)
            pairs.append((f"{split} policy {key}", policy[key], mine[split][mine_key]))
        for category, value in mine[split]["categories"].items():
            pairs.append((f"{split} {category} 1%", half["groups"][category]["positions"]["first_space"]["rate"]["1%"], value))
    for label, stored_value, mine_value in pairs:
        if (stored_value is None) != (mine_value is None):
            raise SystemExit(f"{mine['method']} {label}: results json {stored_value} but recount {mine_value}")
    pairs = [(label, a, b) for label, a, b in pairs if a is not None]
    worst = max(pairs, key=lambda item: abs(item[1] - item[2]))
    return worst, len(pairs)


def sklearn_check(mine):
    """A second AUC from scikit-learn, if it is installed."""
    try:
        from sklearn.metrics import roc_auc_score
    except ImportError:
        return None
    test = mine["_halves"][1]
    return float(roc_auc_score(test.zh.astype(int), test.at_first_space))


def compare_with_claims(mine):
    claim = CLAIMS.get(mine["method"])
    if claim is None:
        return []
    test, dev = mine["test"], mine["dev"]
    rows = [("test AUC", claim["auc"], test["auc"], 1.0, claim.get("auc_digits", 3)),
            ("test recall 1%", claim["recall"], test["recall_1%"], 100, 1),
            ("test FS 1%", claim["fs"], test["fs_1%"], 100, 1),
            ("test k=3 recall", claim["k3_recall"], test["k3_recall"], 100, 1),
            ("test k=3 FS", claim["k3_fs"], test["k3_fs"], 100, 1),
            ("test policy recall", claim["policy_recall"], test["policy_recall"], 100, 1),
            ("test policy FS", claim["policy_fs"], test["policy_fs"], 100, claim.get("policy_fs_digits", 1)),
            ("test letters median", claim["letters_median"], test["letters_median"], 1, 0),
            ("dev recall 1%", claim["dev_recall"], dev["recall_1%"], 100, 1),
            ("dev FS 1%", claim["dev_fs"], dev["fs_1%"], 100, 1)]
    lines = []
    for label, claimed, value, scale, digits in rows:
        if claimed is None:
            continue
        mine_text = f"{value * scale:.{digits}f}"
        verdict = "match" if abs(float(mine_text) - claimed) < 1e-9 else "MISMATCH"
        lines.append((label, claimed, mine_text, verdict))
    return lines


def paired_bootstrap(a, b, resamples=2000, seed=20261205):
    """95% interval of test recall(a) - recall(b) at each method's dev 1% cut, resampling Chinese streams."""
    ta, tb = a["_halves"][1], b["_halves"][1]
    sa = ta.at_first_space[ta.zh] > a["cuts"]["first_space"]["1%"]
    sb = tb.at_first_space[tb.zh] > b["cuts"]["first_space"]["1%"]
    rng = np.random.default_rng(seed)
    n = sa.size
    draws = rng.integers(0, n, size=(resamples, n))
    differences = sa[draws].mean(axis=1) - sb[draws].mean(axis=1)
    return float(sa.mean() - sb.mean()), float(np.percentile(differences, 2.5)), float(np.percentile(differences, 97.5))


def main():
    global dev_cases, test_cases
    dev_cases, test_cases = read_cases("dev"), read_cases("test")
    methods = sys.argv[1:] or sorted(path.stem for path in RESULTS.glob("*.json") if path.stem != "summary")
    recounts = {}
    print("method                          test AUC  sklearn   test recall/FS at dev 1%   policy recall/FS  "
          "median  own-cut recall  | worst gap to results json")
    for method in methods:
        mine = recount(method)
        recounts[method] = mine
        worst, count = compare_with_results(mine)
        sk = sklearn_check(mine)
        t = mine["test"]
        print(f"{method:31s} {t['auc']:.4f}   {sk if sk is None else f'{sk:.4f}'}   "
              f"{100 * t['recall_1%']:5.1f}% / {100 * t['fs_1%']:4.2f}%          "
              f"{100 * t['policy_recall']:5.1f}% / {100 * t['policy_fs']:4.2f}%    {t['letters_median'] or 0:.0f}       "
              f"{100 * t['recall_own_1%']:5.1f}%         | {worst[0]}: {worst[1]} vs {worst[2]} "
              f"(gap {abs(worst[1] - worst[2]):.2e}, {count} numbers)")
    print("\nClaims in the task text against my recount (best variant of each family):")
    for method in BEST:
        if method not in recounts:
            continue
        for label, claimed, value, verdict in compare_with_claims(recounts[method]):
            print(f"  {method:26s} {label:20s} claimed {claimed:<7} recount {value:<7} {verdict}")
    print("\nPer category at the dev 1% first-space cut (test half):")
    categories = sorted(recounts[BEST[0]]["test"]["categories"]) if BEST[0] in recounts else []
    print("  " + " " * 26 + "  ".join(f"{c[:16]:>16s}" for c in categories))
    for method in BEST:
        if method in recounts:
            cells = "  ".join(f"{100 * recounts[method]['test']['categories'][c]:15.1f}%" for c in categories)
            print(f"  {method:26s}{cells}")
    present = [m for m in BEST if m in recounts]
    if len(present) >= 2:
        print("\nPaired bootstrap of test recall at each method's own dev 1% cut (Chinese streams resampled, 2,000 draws):")
        for i, a in enumerate(present):
            for b in present[i + 1:]:
                d, lo, hi = paired_bootstrap(recounts[a], recounts[b])
                print(f"  {a} - {b}: {100 * d:+.2f} points, 95% interval [{100 * lo:+.2f}, {100 * hi:+.2f}]")
    print("\nBinomial standard error on test: recall near 98% of 4,483 Chinese streams is "
          f"{100 * math.sqrt(0.98 * 0.02 / 4483):.2f} points; a false-switch rate near 1% of 6,295 English streams is "
          f"{100 * math.sqrt(0.01 * 0.99 / 6295):.2f} points.")
    summary = {m: {k: v for k, v in r.items() if k != "_halves"} for m, r in recounts.items()}
    (AUDIT / "recount_output.json").write_text(json.dumps(summary, indent=1) + "\n", encoding="utf-8", newline="\n")
    print("\nwrote audit/recount_output.json")


if __name__ == "__main__":
    main()
