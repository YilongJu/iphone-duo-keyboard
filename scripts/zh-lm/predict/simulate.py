"""Runs the Chinese prediction benchmark of docs/zh-prediction-benchmark-design.md.

The typist writes each clean clause after its context, one word at a time, and taps the longest
prediction that starts the rest of the clause. The script runs every design of the design
document at k = 3 to 7, and writes build/zh-lm/predict/results/SPLIT.json with the KSR of each
design and k, overall and for the clauses with and without text before them, the share of
clauses whose first word or longer is a prediction at the first boundary, and the counts of
model reads.

The model runs through build/zh-lm/tools/zh_predict_cli (the keyboard's C scorer). An N request
gives the TOP = 1024 most likely next ids. A ranking of A, A-save, R or R-save could need a word
whose first character is outside those ids, or a word of a character past the first WORDS_PER_CHAR
words of that character. For each boundary the script computes the highest score such a word
could get, and counts the boundaries where that bound reaches the last place the design needs
(the 7th item, or the 16th word of the pool of R). The report gives the count, and 0 means that
the cut changed no list.

Usage, in WSL from the worktree root (cpu_lock.py sets the thread count):
  python3 scripts/zh-lm/finetune/cpu_lock.py run --label zh-predict --threads 4 -- \\
    python3 scripts/zh-lm/predict/simulate.py dev
  python3 ... simulate.py test DESIGN      (the test clauses, with one design only)
"""
import json
import math
import os
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
CLI = ROOT / "build" / "zh-lm" / "tools" / "zh_predict_cli"
MODEL = ROOT / "build" / "zh-lm" / "models" / "wenzhong2-gpt2-110m-ft" / "model.Q4_K_M.gguf"
VOCAB = ROOT / "Shared" / "wenzhong2-vocab.txt"
DICTIONARY = ROOT / "Shared" / "pinyin-dictionary.txt"
OUT = ROOT / "build" / "zh-lm" / "predict" / "results"
START = 511
TOP = 1024
CONTEXT_IDS = 96
WORDS_PER_CHAR = 50
POOL = 16
KS = [3, 4, 5, 6, 7]
SHOWN = max(KS)
DESIGNS = ["U", "C", "A", "A-save", "R", "R-save"]
READS = {"U": 0, "C": 1, "A": 1, "A-save": 1, "R": 3, "R-save": 3}
HAN = re.compile(r"^[一-鿿]+$")
FILES = {
    "dev": [ROOT / "scripts/zh-lm/data/cases/zh-context.dev.jsonl", ROOT / "scripts/typing-evaluation/cases/pinyin.dev.jsonl"],
    "test": [ROOT / "scripts/zh-lm/data/cases/zh-context.test.jsonl", ROOT / "scripts/typing-evaluation/cases/pinyin.test.jsonl"],
}


def read_vocabulary():
    lines = VOCAB.read_text(encoding="utf-8").split("\n")
    ids = {line: index for index, line in enumerate(lines)}
    unknown = ids["[UNK]"]
    # The cut of Shared/ChineseTokenizer.swift and of the adapter "bert-chars": one id per code
    # point, white space dropped.
    encode = lambda text: [ids.get(char, unknown) for char in text if not char.isspace()]
    return encode, lines


def read_dictionary():
    words = {}
    for line in DICTIONARY.read_text(encoding="utf-8").splitlines():
        spelling, word, frequency = line.split("\t")
        if not HAN.match(word):
            continue
        frequency = float(frequency)
        letters = len(spelling.replace(" ", ""))
        # A word with two spellings keeps the spelling of its higher frequency.
        if word not in words or frequency > words[word][0]:
            words[word] = (frequency, letters)
    return words


class Dictionary:
    def __init__(self):
        self.words = read_dictionary()
        total = sum(frequency for frequency, _ in self.words.values())
        self.log_share_all = {word: math.log(frequency / total) for word, (frequency, _) in self.words.items()}
        self.longest = max(len(word) for word in self.words)
        self.max_letters = max(letters for _, letters in self.words.values())
        by_first = {}
        for word, (frequency, letters) in self.words.items():
            by_first.setdefault(word[0], []).append((frequency, word))
        self.by_first = {}
        self.unseen_share = {}
        for char, items in by_first.items():
            items.sort(key=lambda item: (-item[0], item[1]))
            total_char = sum(frequency for frequency, _ in items)
            kept = items[:WORDS_PER_CHAR]
            self.by_first[char] = [(word, math.log(frequency / total_char)) for frequency, word in kept]
            # The highest share of a word of this character that the lists leave out.
            self.unseen_share[char] = math.log(items[WORDS_PER_CHAR][0] / total_char) if len(items) > WORDS_PER_CHAR else None
        self.unigram = [word for word, _ in sorted(self.log_share_all.items(), key=lambda item: (-item[1], item[0]))][:SHOWN]

    def letters(self, word):
        return self.words[word][1]

    def segment(self, text):
        """The cut of the design: the words of the dictionary with the highest product of
        frequencies. A character outside the dictionary is a word of its own."""
        unknown = math.log(1e-12)
        best = [(0.0, None)] + [(-math.inf, None)] * len(text)
        for end in range(1, len(text) + 1):
            for start in range(max(0, end - self.longest), end):
                piece = text[start:end]
                if piece in self.log_share_all:
                    score = self.log_share_all[piece]
                elif end - start == 1:
                    score = unknown
                else:
                    continue
                if best[start][0] + score > best[end][0]:
                    best[end] = (best[start][0] + score, start)
        words, end = [], len(text)
        while end > 0:
            start = best[end][1]
            words.append(text[start:end])
            end = start
        return words[::-1]


class Model:
    def __init__(self, threads):
        self.process = subprocess.Popen(
            ["taskset", "-c", "0-15", "nice", "-n", "10", str(CLI), str(MODEL), str(threads), str(START), str(TOP)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, encoding="utf-8", bufsize=1)
        ready = self.process.stdout.readline()
        if not ready.startswith("ready "):
            raise SystemExit(f"zh_predict_cli did not start: {ready!r}")
        self.next_cache, self.score_cache = {}, {}
        self.reads = {"N": 0, "S": 0}

    def ask(self, line):
        self.process.stdin.write(line + "\n")
        answer = self.process.stdout.readline()
        if not answer:
            raise SystemExit(f"zh_predict_cli stopped at the request {line[:80]!r}")
        return answer.rstrip("\n")

    def next(self, context_ids):
        key = tuple(context_ids)
        if key not in self.next_cache:
            self.reads["N"] += 1
            answer = self.ask("N\t" + " ".join(map(str, context_ids)))
            pairs = [part.split(":") for part in answer.split(" ")]
            self.next_cache[key] = [(int(token), float(value)) for token, value in pairs]
        return self.next_cache[key]

    def score(self, context_ids, candidates):
        key = tuple(context_ids)
        missing = [ids for ids in candidates if (key, tuple(ids)) not in self.score_cache]
        for first in range(0, len(missing), 8):
            part = missing[first:first + 8]
            self.reads["S"] += 1
            answer = self.ask("S\t" + "\t".join([" ".join(map(str, context_ids))] + [" ".join(map(str, ids)) for ids in part]))
            for ids, value in zip(part, answer.split("\t")):
                self.score_cache[(key, tuple(ids))] = float(value)
        return [self.score_cache[(key, tuple(ids))] for ids in candidates]


class Predictor:
    def __init__(self, dictionary, encode, lines, model):
        self.dictionary, self.encode, self.lines, self.model = dictionary, encode, lines, model
        self.cache = {}
        self.cut_reached = {design: 0 for design in DESIGNS}
        self.boundaries = {design: 0 for design in DESIGNS}

    def predict(self, design, context):
        key = (design, context)
        if key in self.cache:
            return self.cache[key]
        self.boundaries[design] += 1
        if design == "U":
            result = list(self.dictionary.unigram)
        else:
            context_ids = self.encode(context)[-CONTEXT_IDS:]
            top = self.model.next(context_ids)
            if design == "C":
                result = [self.lines[token] for token, _ in top if HAN.match(self.lines[token])
                          and self.lines[token] in self.dictionary.words][:SHOWN]
                # A character outside the TOP ids has a lower probability than every id inside.
                if len(result) < SHOWN:
                    self.cut_reached[design] += 1
            else:
                result = self.rank_words(design, context_ids, top)
        self.cache[key] = result
        return result

    def rank_words(self, design, context_ids, top):
        save = design.endswith("save")
        scored, bound = [], -math.inf
        lowest = top[-1][1]
        for token, value in top:
            char = self.lines[token]
            if char not in self.dictionary.by_first:
                continue
            for word, log_share in self.dictionary.by_first[char]:
                scored.append((value + log_share + (math.log(self.dictionary.letters(word)) if save else 0.0), word))
            unseen = self.dictionary.unseen_share[char]
            if unseen is not None:
                bound = max(bound, value + unseen + (math.log(self.dictionary.max_letters) if save else 0.0))
        # A word of a character outside the TOP ids: its share is 1 at most.
        bound = max(bound, lowest + (math.log(self.dictionary.max_letters) if save else 0.0))
        scored.sort(key=lambda item: (-item[0], item[1]))
        needed = POOL if design.startswith("R") else SHOWN
        if design.startswith("R"):
            # The pool of R comes from the ranking of A.
            pool_scored = scored if not save else sorted(
                ((score - math.log(self.dictionary.letters(word)), word) for score, word in scored),
                key=lambda item: (-item[0], item[1]))
            pool = [word for _, word in pool_scored[:POOL]]
            if len(pool_scored) < POOL or pool_scored[POOL - 1][0] <= (bound - (math.log(self.dictionary.max_letters) if save else 0.0)):
                self.cut_reached[design] += 1
            full = self.model.score(context_ids, [self.encode(word) for word in pool])
            ranked = sorted(
                ((value + (math.log(self.dictionary.letters(word)) if save else 0.0), word) for value, word in zip(full, pool)),
                key=lambda item: (-item[0], item[1]))
            return [word for _, word in ranked[:SHOWN]]
        if len(scored) < needed or scored[needed - 1][0] <= bound:
            self.cut_reached[design] += 1
        return [word for _, word in scored[:SHOWN]]


def read_cases(split):
    cases = []
    for path in FILES[split]:
        for line in path.read_text(encoding="utf-8").splitlines():
            case = json.loads(line)
            if case["category"] != "clean":
                continue
            syllables = case["intended_pinyin"].split(" ")
            if len(syllables) != len(case["intended"]):
                raise SystemExit(f"{case['id']}: {len(syllables)} syllables for {len(case['intended'])} characters")
            cases.append({"id": case["id"], "context": case.get("context") or "", "intended": case["intended"],
                          "letters": [len(syllable) for syllable in syllables]})
    return cases


def simulate(predictor, dictionary, design, case, k):
    text, letters, context = case["intended"], case["letters"], case["context"]
    position, cost, first_hit = 0, 0, None
    while position < len(text):
        shown = predictor.predict(design, context + text[:position])[:k]
        matches = [word for word in shown if text.startswith(word, position)]
        if first_hit is None:
            first_hit = bool(matches)
        if matches:
            position += len(max(matches, key=len))
            cost += 1
            continue
        word = dictionary.segment(text[position:])[0]
        cost += sum(letters[position:position + len(word)]) + 1
        position += len(word)
    return cost, first_hit


def baseline(dictionary, case):
    text, letters, position, cost = case["intended"], case["letters"], 0, 0
    for word in dictionary.segment(text):
        cost += sum(letters[position:position + len(word)]) + 1
        position += len(word)
    return cost


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in FILES:
        raise SystemExit("usage: simulate.py dev|test [DESIGN]")
    split = sys.argv[1]
    designs = sys.argv[2:] or DESIGNS
    if split == "test" and len(designs) != 1:
        raise SystemExit("the test clauses run with one design, the one the dev run chose")
    encode, lines = read_vocabulary()
    dictionary = Dictionary()
    model = Model(int(os.environ.get("CPU_LOCK_THREADS", "4")))
    predictor = Predictor(dictionary, encode, lines, model)
    cases = read_cases(split)
    costs = [baseline(dictionary, case) for case in cases]
    started = time.time()
    results = {}
    for design in designs:
        results[design] = {}
        for k in KS:
            groups = {"all": [0, 0], "with context": [0, 0], "without context": [0, 0]}
            hits = {"all": 0, "with context": 0, "without context": 0}
            counts = {"all": 0, "with context": 0, "without context": 0}
            for case, cost_without in zip(cases, costs):
                cost_with, first_hit = simulate(predictor, dictionary, design, case, k)
                for group in ("all", "with context" if case["context"] else "without context"):
                    groups[group][0] += cost_with
                    groups[group][1] += cost_without
                    hits[group] += first_hit
                    counts[group] += 1
            results[design][str(k)] = {
                group: {"ksr": 1 - used / without, "key_presses_with": used, "key_presses_without": without,
                        "first_boundary_hit": hits[group] / counts[group], "clauses": counts[group]}
                for group, (used, without) in groups.items()}
            print(f"{design} k={k}: KSR {results[design][str(k)]['all']['ksr']:.4f}, "
                  f"first hit {results[design][str(k)]['all']['first_boundary_hit']:.4f}, "
                  f"{time.time() - started:.0f} s, reads {model.reads}", flush=True)
    summary = {
        "split": split, "clauses": len(cases), "designs": designs, "results": results,
        "mean_ksr_k4_to_7": {design: sum(results[design][str(k)]["all"]["ksr"] for k in (4, 5, 6, 7)) / 4 for design in designs},
        "mean_ksr_k3_to_5": {design: sum(results[design][str(k)]["all"]["ksr"] for k in (3, 4, 5)) / 3 for design in designs},
        "mean_ksr_k4_to_7_without_context": {
            design: sum(results[design][str(k)]["without context"]["ksr"] for k in (4, 5, 6, 7)) / 4 for design in designs},
        "boundaries": predictor.boundaries, "cut_reached": predictor.cut_reached, "model_reads": model.reads,
        "settings": {"top": TOP, "words_per_char": WORDS_PER_CHAR, "pool": POOL, "context_ids": CONTEXT_IDS,
                     "start_token": START, "model": str(MODEL.relative_to(ROOT))},
    }
    OUT.mkdir(parents=True, exist_ok=True)
    name = split if split == "dev" else f"test-{designs[0]}"
    (OUT / f"{name}.json").write_text(json.dumps(summary, indent=1, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({key: summary[key] for key in ("mean_ksr_k4_to_7", "mean_ksr_k3_to_5",
                      "mean_ksr_k4_to_7_without_context", "cut_reached", "model_reads")}, indent=1))
    model.process.stdin.close()
    model.process.wait()


if __name__ == "__main__":
    main()
