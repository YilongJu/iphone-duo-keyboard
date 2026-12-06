"""engine_native: auto language detectors that read only the shipped C engine and its two lexicons.
They add no bytes to the app beyond a few model weights.

For every typed segment (a run of characters without a space), the C program
engine_native_features.c, built in WSL, asks the engine:
  - the Pinyin engine (Shared/lexicon-pinyin.bin): the log probability of its best reading, with
    slips and without slips, and how many letters its readings cover;
  - the English engine (Shared/lexicon-english.bin): its reading of the segment, the log
    probability of the best reading and of the text as typed, whether the word is known, and the
    most probable longer word that starts with the letters.
Two logistic models of 2 to 5 weights each, fit on the dev half, turn these numbers into p: one
for a segment that a space has ended, one for a segment still being typed. A prefix with several
segments gets the sum of the logits of its segments.

The numbers come from outside Python, so this file writes the prediction files itself, in the
format of run_detector.py. The meta file holds the engine time per call: the time of the engine
calls for the segment being typed, measured in WSL, as the keyboard would make them on each key.

Usage, from the worktree root:
    PYTHONUTF8=1 uv run --with numpy python scripts/auto-language/detectors/engine_native.py engine --split dev
    PYTHONUTF8=1 uv run --with numpy python scripts/auto-language/detectors/engine_native.py predict --split dev
At the end, once:
    ... engine_native.py engine --split test
    ... engine_native.py predict --split both
"engine" writes the segments of one half, runs engine_native_run.sh in WSL and checks its output
against duo_cli. "predict" fits every variant on dev and writes predictions/<variant>.<split>.tsv
and .meta.json.
"""
import argparse
import json
import math
import statistics
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import benchmark  # noqa: E402

WSL_ROOT = "/mnt/d/Github/iphone-duo-keyboard/build/worktrees/auto-lang"
RUN_SCRIPT = f"{WSL_ROOT}/scripts/auto-language/engine_native_run.sh"
FEATURE_FIELDS = [
    "py_count", "py_score", "py_consumed", "py_kept", "py_first_word_consumed", "py_full_count",
    "pyx_score", "pyx_kept",
    "en_text", "en_best", "en_as_typed", "en_chosen", "en_chosen_slip", "en_known",
    "enx_as_typed",
    "pred_count", "pred_best",
    "ns_py", "ns_pyx", "ns_en_readings", "ns_en_known", "ns_enx", "ns_pred", "py_text",
]
TEXT_FIELDS = {"en_text", "py_text"}

# p = sigmoid(logit / LOGIT_SCALE). The scale keeps confident logits apart in float64, so no two
# streams tie at p = 1.0. It changes no order, and p >= 0.5 still means logit >= 0.
LOGIT_SCALE = 8.0
# The L2 penalty of the logistic fit, on standardized features. It only keeps Newton's method
# stable when a feature separates the classes almost perfectly.
L2 = 1e-3


def segments_path(split: str) -> Path:
    return benchmark.PREDICTIONS_DIR / f"engine_native_segments.{split}.tsv"


def features_path(split: str) -> Path:
    return benchmark.PREDICTIONS_DIR / f"engine_native_features.{split}.tsv"


# ---- Segments ----

def prefix_segments(prefix: str) -> list[tuple[str, str, int]]:
    """The segments of a prefix as (previous segment, segment, open). The last segment is open
    when the prefix does not end with a space, so the person is still typing it."""
    closed = prefix.endswith(" ")
    parts = prefix.rstrip(" ").split(" ")
    if any(not part for part in parts):
        raise ValueError(f"prefix {prefix!r} holds an empty segment")
    keys = []
    for index, segment in enumerate(parts):
        previous = parts[index - 1] if index > 0 else ""
        is_open = int(index == len(parts) - 1 and not closed)
        keys.append((previous, segment, is_open))
    return keys


def write_segments(split: str) -> int:
    """Writes every distinct segment of every prefix of one half, for the C program."""
    cases = benchmark.load_cases(split)
    keys = {}
    for case in cases:
        stream = case["stream"]
        for k in range(1, len(stream) + 1):
            for key in prefix_segments(stream[:k]):
                if key not in keys:
                    keys[key] = f"s{len(keys)}"
    benchmark.PREDICTIONS_DIR.mkdir(exist_ok=True)
    with segments_path(split).open("w", encoding="utf-8", newline="\n") as output:
        for (previous, segment, is_open), name in keys.items():
            output.write(f"{name}\t{previous}\t{segment}\t{is_open}\n")
    return len(keys)


def run_engine(split: str) -> None:
    count = write_segments(split)
    print(f"wrote {segments_path(split).name}: {count} distinct segments")
    completed = subprocess.run(["wsl.exe", "-d", "Ubuntu", "--", "bash", RUN_SCRIPT, split])
    if completed.returncode != 0:
        raise SystemExit(f"engine_native_run.sh {split} failed with exit code {completed.returncode}")
    check_engine_output(split)


# ---- Reading the engine output ----

def segment_names(split: str) -> dict[str, tuple[str, str, int]]:
    names = {}
    with segments_path(split).open(encoding="utf-8") as rows:
        for row in rows:
            name, previous, segment, is_open = row.rstrip("\n").split("\t")
            names[name] = (previous, segment, int(is_open))
    return names


def load_features(split: str) -> dict[tuple[str, str, int], dict]:
    """The engine numbers of every distinct segment of one half, by (previous, segment, open)."""
    names = segment_names(split)
    features = {}
    with features_path(split).open(encoding="utf-8") as rows:
        header = next(rows).rstrip("\n").split("\t")
        if header != ["key"] + FEATURE_FIELDS:
            raise SystemExit(f"{features_path(split)}: the fields are {header}, expected {['key'] + FEATURE_FIELDS}")
        for row in rows:
            fields = row.rstrip("\n").split("\t")
            if len(fields) != len(header):
                raise SystemExit(f"{features_path(split)}: a line with {len(fields)} fields: {row!r}")
            key = names[fields[0]]
            if key in features:
                raise SystemExit(f"{features_path(split)}: a second line for {fields[0]}")
            entry = {}
            for field, text in zip(FEATURE_FIELDS, fields[1:]):
                entry[field] = text if field in TEXT_FIELDS else float(text)
            features[key] = entry
    missing = len(names) - len(features)
    if missing:
        raise SystemExit(f"{features_path(split)}: {missing} segments have no line")
    return features


def check_engine_output(split: str) -> None:
    """Checks that the feature program gives the reading and score of duo_cli on the segments
    that duo_cli also read, so the features are the numbers of the shipped command line tool."""
    features = load_features(split)
    names = segment_names(split)
    prefix = benchmark.PREDICTIONS_DIR / f"engine_native_duo_cli.{split}"
    pinyin_checked = english_checked = 0
    with open(f"{prefix}.pinyin.tsv", encoding="utf-8") as rows:
        for row in rows:
            fields = row.rstrip("\n").split("\t")
            entry = features[names[fields[0]]]
            if len(fields) != 3 or fields[1] != entry["py_text"] or abs(float(fields[2]) - entry["py_score"]) > 1e-3:
                raise SystemExit(f"duo_cli pinyin and engine_native_features disagree on {names[fields[0]]}: {fields} vs "
                                 f"{entry['py_text']} {entry['py_score']}")
            pinyin_checked += 1
    with open(f"{prefix}.english.tsv", encoding="utf-8") as rows:
        for row in rows:
            fields = row.rstrip("\n").split("\t")
            key = names[fields[0]]
            # duo_cli english reads every segment as one that a space ended. The feature program
            # reads an open segment without the comma reading of its last letter.
            if key[2] == 1:
                continue
            if fields[1] != features[key]["en_text"]:
                raise SystemExit(f"duo_cli english and engine_native_features disagree on {key}: {fields[1]!r} vs "
                                 f"{features[key]['en_text']!r}")
            english_checked += 1
    print(f"{split}: duo_cli and engine_native_features agree on {pinyin_checked} Pinyin and {english_checked} English readings")


# ---- Features of one segment ----

def edit_distance(first: str, second: str) -> int:
    previous = list(range(len(second) + 1))
    for row, a in enumerate(first, start=1):
        current = [row]
        for column, b in enumerate(second, start=1):
            current.append(min(previous[column] + 1, current[column - 1] + 1, previous[column - 1] + (a != b)))
        previous = current
    return previous[-1]


def english_with_completion(score: float, entry: dict, is_open: int) -> float:
    """For a segment still being typed, the better of the segment read as a whole word and the
    most probable longer word that starts with its letters."""
    if is_open and entry["pred_count"] >= 1:
        return max(score, entry["pred_best"])
    return score


def feature_value(name: str, key: tuple[str, str, int], entry: dict) -> float:
    _, segment, is_open = key
    if name == "py":
        return entry["py_score"]
    if name == "pyx":
        return entry["pyx_score"]
    if name == "n":
        return float(len(segment.replace("'", "")))
    if name == "en":
        return english_with_completion(entry["en_best"], entry, is_open)
    if name == "enx":
        return english_with_completion(entry["enx_as_typed"], entry, is_open)
    if name == "known":
        return entry["en_known"]
    if name == "en_same":
        return float(entry["en_text"] == segment)
    if name == "en_dist":
        return float(edit_distance(entry["en_text"], segment))
    if name == "unk":
        # The English engine leaves the text as typed, and the text is not an English word:
        # the engine finds no reading of it.
        return float(entry["en_known"] == 0 and entry["en_text"] == segment)
    if name == "first_word":
        return entry["py_first_word_consumed"]
    if name == "pyx_kept":
        return entry["pyx_kept"]
    raise KeyError(name)


# ---- Variants ----

# Each variant names the features of its two logistic models (each model also has an intercept)
# and the engine calls that the keyboard would make for the segment being typed: "calls_open"
# on a key inside a word, "calls_closed" on the space that ends it. The feature sets come from a
# search on dev with 2-fold cross-validation inside dev (see the notes at the end of this file).
#
# Feature names:
#   py        log probability of the best Pinyin reading, slips allowed (duo_cli pinyin score=1)
#   pyx       the same with no slips: letters that no exact spelling covers cost 16 each
#   pyx_kept  count of letters that no exact Pinyin spelling covers
#   first_word  letters covered by the longest word at the start (second candidate of candidates=16)
#   en        log probability of the best English reading, slips allowed; for a segment still being
#             typed, the better of that and the most probable longer word that starts with it
#   enx       the same with no slips: the text as typed (a known word, or an unknown word's price)
#   en_same   1 when the English reading is the typed text (duo_cli english)
#   unk       1 when the English reading is the typed text and the text is no English word
#   n         count of letters
VARIANTS = {
    # Only what duo_cli prints: the Pinyin score of score=1, the letters of the longest word of
    # candidates=COUNT, the English reading (equal to the typed text or not), and the letters.
    "engine_native_cli": {
        "closed": ["py", "n", "en_same", "first_word"],
        "open": ["py", "n", "en_same", "first_word"],
        "calls_closed": ["ns_py", "ns_en_readings"],
        "calls_open": ["ns_py", "ns_en_readings"],
    },
    # The log-likelihood comparison alone: Pinyin score against English score, both with slips.
    "engine_native_llr": {
        "closed": ["py", "en"],
        "open": ["py", "en"],
        "calls_closed": ["ns_py", "ns_en_readings"],
        "calls_open": ["ns_py", "ns_en_readings", "ns_pred"],
    },
    # Both scores with slips, the letters, and whether the English engine gives up on the text.
    "engine_native_slip": {
        "closed": ["py", "en", "n", "unk"],
        "open": ["py", "en", "n", "unk"],
        "calls_closed": ["ns_py", "ns_en_readings", "ns_en_known"],
        "calls_open": ["ns_py", "ns_en_readings", "ns_en_known", "ns_pred"],
    },
    # Scores without slips on every key. On the space, also the English reading with slips, the
    # reading that English autocorrect computes on that space anyway.
    "engine_native_mixed": {
        "closed": ["pyx", "enx", "pyx_kept", "en_same"],
        "open": ["pyx", "enx"],
        "calls_closed": ["ns_pyx", "ns_enx", "ns_en_readings"],
        "calls_open": ["ns_pyx", "ns_enx", "ns_pred"],
    },
    # Scores without slips only: the cheapest calls.
    "engine_native_fast": {
        "closed": ["pyx", "enx", "n", "pyx_kept"],
        "open": ["pyx", "enx"],
        "calls_closed": ["ns_pyx", "ns_enx"],
        "calls_open": ["ns_pyx", "ns_enx", "ns_pred"],
    },
}


def has_letters(segment: str) -> bool:
    return any(character != "'" for character in segment)


class Model:
    """A logistic model on standardized features, fit by Newton's method with a small L2 penalty."""

    def __init__(self, features: list[str]):
        self.features = features
        self.mean = None
        self.std = None
        self.weights = None

    def matrix(self, keys, table) -> np.ndarray:
        return np.array([[feature_value(name, key, table[key]) for name in self.features] for key in keys], dtype=float)

    def fit(self, x: np.ndarray, y: np.ndarray, sample_weight: np.ndarray) -> None:
        if not np.all(np.isfinite(x)):
            raise SystemExit(f"features {self.features}: the training matrix holds a value that is not finite")
        self.mean = x.mean(axis=0)
        self.std = x.std(axis=0)
        self.std[self.std == 0] = 1.0
        z = np.column_stack([(x - self.mean) / self.std, np.ones(len(x))])
        w = np.zeros(z.shape[1])
        penalty = L2 * np.eye(z.shape[1])
        penalty[-1, -1] = 0.0
        total = sample_weight.sum()
        for _ in range(100):
            p = 1.0 / (1.0 + np.exp(-(z @ w)))
            gradient = z.T @ (sample_weight * (p - y)) / total + penalty @ w
            hessian = (z * (sample_weight * p * (1 - p))[:, None]).T @ z / total + penalty
            step = np.linalg.solve(hessian, gradient)
            w -= step
            if np.max(np.abs(step)) < 1e-10:
                break
        else:
            raise SystemExit(f"features {self.features}: Newton's method did not converge in 100 steps")
        self.weights = w

    def logit(self, x: np.ndarray) -> np.ndarray:
        return ((x - self.mean) / self.std) @ self.weights[:-1] + self.weights[-1]

    def raw_weights(self) -> dict:
        """The weights on the unscaled features, as the keyboard would ship them."""
        scaled = self.weights[:-1] / self.std
        intercept = self.weights[-1] - float(np.sum(scaled * self.mean))
        return {"weights": dict(zip(self.features, map(float, scaled))), "intercept": float(intercept)}


class Detector:
    """One variant: the two models, fit on dev, and the logits of every prefix."""

    def __init__(self, name: str, spec: dict):
        self.name = name
        self.spec = spec
        self.closed = Model(spec["closed"])
        self.open = Model(spec["open"])

    def weight_count(self) -> int:
        return len(self.spec["closed"]) + 1 + len(self.spec["open"]) + 1

    def size_bytes(self) -> int:
        # The engine and both lexicons ship already. The method adds its weights as 32-bit floats.
        return 4 * self.weight_count()

    def fit(self, cases: list[dict], table: dict) -> None:
        closed_keys, closed_labels = [], []
        open_keys, open_labels, open_weights = [], [], []
        for case in cases:
            label = 1.0 if case["language"] == "zh" else 0.0
            stream = case["stream"]
            first = benchmark.first_space_k(stream)
            if stream[first - 1] == " ":
                closed_keys.append(prefix_segments(stream[:first])[0])
                closed_labels.append(label)
            # The early prefixes: the letters before the first space. Each stream counts once in all.
            early = [stream[:k] for k in range(1, first) if has_letters(stream[:k])]
            if stream[first - 1] != " ":
                early.append(stream[:first])
            for prefix in early:
                open_keys.append(prefix_segments(prefix)[0])
                open_labels.append(label)
                open_weights.append(1.0 / len(early))
        self.closed.fit(self.closed.matrix(closed_keys, table), np.array(closed_labels), np.ones(len(closed_keys)))
        self.open.fit(self.open.matrix(open_keys, table), np.array(open_labels), np.array(open_weights))

    def segment_logits(self, table: dict) -> dict:
        """The logit of every distinct segment of one half."""
        logits = {}
        for is_open, model in ((0, self.closed), (1, self.open)):
            keys = [key for key in table if key[2] == is_open and has_letters(key[1])]
            if keys:
                logits.update(zip(keys, model.logit(model.matrix(keys, table))))
        return logits

    def prefix_logit(self, prefix: str, logits: dict) -> float:
        keys = prefix_segments(prefix)
        if not has_letters(keys[-1][1]):
            # A segment without a letter cannot be Pinyin, and the Pinyin engine cannot read it.
            return -math.inf
        for key in keys[:-1]:
            if not has_letters(key[1]):
                raise SystemExit(f"prefix {prefix!r}: a finished segment without a letter")
        return float(sum(logits[key] for key in keys))

    def engine_ns(self, prefix: str, table: dict) -> float:
        """The engine time of one call: the calls of this variant for the segment being typed.
        The keyboard keeps the numbers of finished segments, so it reads only that segment."""
        key = prefix_segments(prefix)[-1]
        entry = table[key]
        calls = self.spec["calls_open"] if key[2] else self.spec["calls_closed"]
        return float(sum(entry[call] for call in calls))


def probability(logit: float) -> float:
    if logit == -math.inf:
        return 0.0
    return 1.0 / (1.0 + math.exp(-logit / LOGIT_SCALE))


def write_predictions(detector: Detector, split: str, cases: list[dict], table: dict, fit_seconds: float) -> None:
    logits = detector.segment_logits(table)
    path = benchmark.PREDICTIONS_DIR / f"{detector.name}.{split}.tsv"
    partial = path.with_suffix(".tsv.partial")
    timings = []
    with partial.open("w", encoding="utf-8", newline="\n") as output:
        for case in cases:
            stream = case["stream"]
            for k in range(1, len(stream) + 1):
                prefix = stream[:k]
                p = probability(detector.prefix_logit(prefix, logits))
                if not (math.isfinite(p) and 0.0 <= p <= 1.0):
                    raise SystemExit(f"{case['id']} k={k}: p={p!r}")
                timings.append(detector.engine_ns(prefix, table))
                output.write(f"{case['id']}\t{k}\t{p!r}\n")
    partial.replace(path)
    ordered = sorted(timings)
    meta = {
        "name": detector.name, "split": split, "detector": f"detectors/engine_native.py:{detector.name}",
        "written_by": "detectors/engine_native.py",
        "size_bytes": detector.size_bytes(), "calls": len(timings),
        "us_per_call": sum(timings) / len(timings) / 1000.0,
        "us_per_call_median": statistics.median(timings) / 1000.0,
        "us_per_call_p99": ordered[int(0.99 * (len(ordered) - 1))] / 1000.0,
        "us_per_call_note": "engine time in WSL (gcc -O2, x86), 4 processes at once, for the segment being "
                            "typed: " + " + ".join(detector.spec["calls_open"]) + " inside a word, "
                            + " + ".join(detector.spec["calls_closed"]) + " on a space",
        "fit_seconds": fit_seconds,
        "closed_model": detector.closed.raw_weights(),
        "open_model": detector.open.raw_weights(),
        "logit_scale": LOGIT_SCALE,
    }
    meta_path = benchmark.PREDICTIONS_DIR / f"{detector.name}.{split}.meta.json"
    meta_path.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8", newline="\n")
    print(f"wrote {path.name}: {len(cases)} streams, {len(timings)} calls, {meta['us_per_call']:.1f} us of engine "
          f"time per call (median {meta['us_per_call_median']:.1f}, 99th percentile {meta['us_per_call_p99']:.1f})")


def predict(split_argument: str, names: list[str]) -> None:
    dev_cases = benchmark.load_cases("dev")
    dev_table = load_features("dev")
    splits = ["dev", "test"] if split_argument == "both" else [split_argument]
    tables = {"dev": dev_table}
    if "test" in splits:
        tables["test"] = load_features("test")
    for name in names:
        detector = Detector(name, VARIANTS[name])
        start = time.perf_counter()
        detector.fit(dev_cases, dev_table)
        fit_seconds = time.perf_counter() - start
        print(f"{name}: fit on dev in {fit_seconds:.1f} s; closed {detector.closed.raw_weights()}; open {detector.open.raw_weights()}")
        for split in splits:
            cases = dev_cases if split == "dev" else benchmark.load_cases("test")
            write_predictions(detector, split, cases, tables[split], fit_seconds)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("command", choices=["engine", "predict"])
    parser.add_argument("--split", required=True, choices=["dev", "test", "both"])
    parser.add_argument("--variants", nargs="+", default=list(VARIANTS), choices=list(VARIANTS))
    arguments = parser.parse_args()
    if arguments.command == "engine":
        if arguments.split == "both":
            raise SystemExit("engine takes --split dev or --split test")
        run_engine(arguments.split)
    else:
        if arguments.split == "test":
            raise SystemExit("predict takes --split dev or --split both, as score.py does")
        predict(arguments.split, arguments.variants)


if __name__ == "__main__":
    main()

# Notes on the engine numbers and the feature choice (dev half only).
#
# - duo_convert_pinyin always reads every letter. A slip costs less than a letter kept as typed
#   (unknown_letter = -16), so its first result covered all letters in all 173,091 distinct dev
#   segments, and kept letters as typed in only 21. Coverage from candidates=COUNT is therefore
#   no signal. The search without slips (pyx, pyx_kept) gives the coverage that does separate.
# - duo_cli english leaves unknown text as typed when no correction is more likely. Of the
#   139,245 dev segments whose English reading equals the typed text, 52,164 are no English word.
#   So "reading equals typed" does not mean "known word". duo_english_words_known (in the C
#   program) tells the two apart, and duo_cli cannot print it.
# - The feature sets come from an exhaustive search over subsets of 2 to 4 features, scored by
#   Pinyin recall at the first space at the 1% English target, with 2-fold cross-validation
#   inside dev (folds by stream position parity, checked again on 3 random 2-fold splits).
#   The open model of the mixed and fast variants came from a second search with the closed
#   model fixed, scored by the two-step policy.
# - A weight for the English class in the fit (0.5 to 8) moved recall by less than 1 point, so
#   the fit gives every stream the same weight.
