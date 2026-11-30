"""Runs the Chinese phrase benchmark of docs/zh-phrase-benchmark-design.md.

The typist, the text, the cut into words and the model process come from simulate.py. This
script adds the row by width, the phrases and the designs C, P1, P3 and W with their settings.
It writes build/zh-lm/predict/results/phrases-SPLIT.json.

A model answer keeps only what the designs read: the 10 characters of design C with their log
probabilities, and the most likely token with its log probability. The script counts the
boundaries where fewer than 10 characters of design C were among the 1,024 ids of the answer
("cut_reached"); 0 means that the cut changed no list.

Usage, in WSL from the worktree root (cpu_lock.py sets the thread count):
  python3 scripts/zh-lm/finetune/cpu_lock.py run --label zh-phrases --threads 4 -- \\
    python3 scripts/zh-lm/predict/simulate_phrases.py dev
  python3 ... simulate_phrases.py test DESIGN SETTING     (for example: test P1 t=0.4)
"""
import json
import math
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import simulate  # noqa: E402

CHARACTERS = 10
LONGEST = 8
LOWEST_T = 0.2
WORD_FIRSTS = 8
WORDS_PER_FIRST = 3
WORDS_SHOWN = 3
WIDTHS = {"opened": 420, "closed": 224}
T_VALUES = [0.2, 0.3, 0.4, 0.5, 0.6]
TW_VALUES = [0.02, 0.05, 0.1]


def item_width(item):
    """Points of one item of the candidate row: max(text width, 40), 20 points per character
    and 10 points at each side (Shared/CandidateBar.swift)."""
    return max(20 * len(item) + 20, 40)


def visible(items, width):
    shown, used = [], 0
    for item in items:
        used += item_width(item)
        if used > width:
            break
        shown.append(item)
    return shown


class CompactModel(simulate.Model):
    """The model process of simulate.py, with a cache that keeps only what the designs read."""

    def __init__(self, threads, lines, predictable):
        super().__init__(threads)
        self.lines, self.predictable = lines, predictable
        self.compact = {}
        self.cut_reached = 0

    def answer(self, context_ids):
        key = tuple(context_ids)
        if key not in self.compact:
            top = super().next(context_ids)
            self.next_cache.pop(key)
            characters = [(self.lines[token], value) for token, value in top if self.lines[token] in self.predictable]
            if len(characters) < CHARACTERS:
                self.cut_reached += 1
            best_token, best_value = top[0]
            self.compact[key] = (characters[:CHARACTERS], self.lines[best_token], best_value)
        return self.compact[key]


class Designs:
    def __init__(self, dictionary, encode, model):
        self.dictionary, self.encode, self.model = dictionary, encode, model
        self.walks = {}
        self.words = {}

    def ids(self, text):
        return self.encode(text)[-simulate.CONTEXT_IDS:]

    def characters(self, context):
        return self.model.answer(self.ids(context))[0]

    def walk(self, context, first):
        """The phrase from `first` with the lowest threshold: the added characters with their
        step probabilities. A higher threshold cuts the list at its first step below it."""
        key = (context, first)
        if key not in self.walks:
            steps, text = [], first
            while len(text) < LONGEST:
                _, token_text, value = self.model.answer(self.ids(context + text))
                probability = math.exp(value)
                if token_text not in self.model.predictable or probability < LOWEST_T:
                    break
                steps.append((token_text, probability))
                text += token_text
            self.walks[key] = steps
        return self.walks[key]

    def phrase(self, context, first, first_log_probability, t):
        """The phrase from `first` at the threshold t, its log probability, and the model reads
        that the phone needs to write it."""
        steps = self.walk(context, first)
        text, log_probability, reads = first, first_log_probability, 0
        for character, probability in steps:
            reads += 1
            if probability < t:
                break
            text += character
            log_probability += math.log(probability)
        else:
            # The last read found the end of the walk, unless the phrase reached 8 characters.
            if len(text) < LONGEST:
                reads += 1
        return text, log_probability, reads

    def scored_words(self, context, characters):
        key = context
        if key not in self.words:
            candidates = []
            for character, _ in characters[:WORD_FIRSTS]:
                kept = [word for word, _ in self.dictionary.by_first.get(character, []) if 2 <= len(word) <= 4]
                candidates += kept[:WORDS_PER_FIRST]
            values = self.model.score(self.ids(context), [self.encode(word) for word in candidates]) if candidates else []
            self.words[key] = (list(zip(candidates, values)), math.ceil(len(candidates) / 8))
        return self.words[key]

    def items(self, design, setting, context):
        """The row's items in their order, and the model reads that the phone needs for them."""
        characters = self.characters(context)
        single = [character for character, _ in characters]
        if design == "C":
            return single, 1
        reads = 1
        phrases = []
        firsts = characters[:3] if design == "P3" else characters[:1]
        for character, value in firsts:
            text, log_probability, needed = self.phrase(context, character, value, setting["t"])
            reads += needed
            if len(text) >= 2:
                phrases.append((log_probability, text))
        if design == "P3":
            phrases.sort(key=lambda item: -item[0])
        items = [text for _, text in phrases]
        if design == "W":
            scored, word_reads = self.scored_words(context, characters)
            reads += word_reads
            kept = [(value, word) for word, value in scored if math.exp(value) >= setting["tw"]]
            kept.sort(key=lambda item: -item[0])
            items += [word for _, word in kept[:WORDS_SHOWN]]
        result = []
        for item in items + single:
            if item not in result:
                result.append(item)
        return result, reads


def simulate_case(designs, dictionary, design, setting, case, width, totals):
    text, letters, context = case["intended"], case["letters"], case["context"]
    position, cost = 0, 0
    while position < len(text):
        items, reads = designs.items(design, setting, context + text[:position])
        shown = visible(items, width)
        totals["boundaries"] += 1
        totals["reads"] += reads
        if shown and text.startswith(shown[0], position):
            totals["first_item_right"] += 1
        matches = [item for item in shown if text.startswith(item, position)]
        if matches:
            best = max(matches, key=len)
            totals["taps"] += 1
            totals["tapped_characters"] += len(best)
            position += len(best)
            cost += 1
            continue
        word = dictionary.segment(text[position:])[0]
        cost += sum(letters[position:position + len(word)]) + 1
        position += len(word)
    return cost


def settings_of(design):
    if design == "C":
        return [{}]
    if design in ("P1", "P3"):
        return [{"t": t} for t in T_VALUES]
    return [{"t": t, "tw": tw} for t in T_VALUES for tw in TW_VALUES]


def name_of(setting):
    return ",".join(f"{key}={value}" for key, value in setting.items()) or "-"


def parse_setting(text):
    if text == "-":
        return {}
    return {key: float(value) for key, value in (part.split("=") for part in text.split(","))}


def run(designs, dictionary, cases, costs, design, setting):
    result = {}
    for width_name, width in WIDTHS.items():
        groups = {"all": [0, 0], "with context": [0, 0], "without context": [0, 0]}
        totals = {"boundaries": 0, "reads": 0, "first_item_right": 0, "taps": 0, "tapped_characters": 0}
        for case, cost_without in zip(cases, costs):
            cost_with = simulate_case(designs, dictionary, design, setting, case, width, totals)
            for group in ("all", "with context" if case["context"] else "without context"):
                groups[group][0] += cost_with
                groups[group][1] += cost_without
        result[width_name] = {
            "ksr": {group: 1 - used / without for group, (used, without) in groups.items()},
            "key_presses": {group: {"with": used, "without": without} for group, (used, without) in groups.items()},
            "reads_per_boundary": totals["reads"] / totals["boundaries"],
            "first_item_right": totals["first_item_right"] / totals["boundaries"],
            "characters_per_tap": totals["tapped_characters"] / max(totals["taps"], 1),
            "boundaries": totals["boundaries"],
        }
    return result


def main():
    if len(sys.argv) < 2 or sys.argv[1] not in ("dev", "test"):
        raise SystemExit("usage: simulate_phrases.py dev | test DESIGN SETTING")
    split = sys.argv[1]
    encode, lines = simulate.read_vocabulary()
    dictionary = simulate.Dictionary()
    predictable = {word for word in dictionary.words if len(word) == 1}
    model = CompactModel(int(os.environ.get("CPU_LOCK_THREADS", "4")), lines, predictable)
    designs = Designs(dictionary, encode, model)
    cases = simulate.read_cases(split)
    # PHRASES_SMOKE=N runs every 50th clause up to N clauses and writes no result file.
    smoke = int(os.environ.get("PHRASES_SMOKE", "0"))
    if smoke:
        cases = cases[::50][:smoke]
    costs = [simulate.baseline(dictionary, case) for case in cases]
    if split == "dev":
        plan = [(design, setting) for design in ("C", "P1", "P3", "W") for setting in settings_of(design)]
    else:
        if len(sys.argv) != 4:
            raise SystemExit("the test clauses run with the chosen design and its setting, and with C")
        plan = [("C", {}), (sys.argv[2], parse_setting(sys.argv[3]))]
    started = time.time()
    results = {}
    for design, setting in plan:
        result = run(designs, dictionary, cases, costs, design, setting)
        results.setdefault(design, {})[name_of(setting)] = result
        print(f"{design} {name_of(setting)}: opened KSR {result['opened']['ksr']['all']:.4f}, "
              f"closed {result['closed']['ksr']['all']:.4f}, reads {result['opened']['reads_per_boundary']:.2f}, "
              f"first right {result['opened']['first_item_right']:.3f}, {time.time() - started:.0f} s, "
              f"model {model.reads}", flush=True)
    summary = {"split": split, "clauses": len(cases), "widths": WIDTHS, "results": results,
               "cut_reached": model.cut_reached, "model_reads": model.reads,
               "settings": {"characters": CHARACTERS, "longest": LONGEST, "lowest_t": LOWEST_T,
                            "word_firsts": WORD_FIRSTS, "words_per_first": WORDS_PER_FIRST,
                            "words_shown": WORDS_SHOWN, "t_values": T_VALUES, "tw_values": TW_VALUES}}
    if smoke:
        print(json.dumps({"cut_reached": model.cut_reached, "model_reads": model.reads}))
        return
    simulate.OUT.mkdir(parents=True, exist_ok=True)
    name = "phrases-dev" if split == "dev" else f"phrases-test-{sys.argv[2]}"
    (simulate.OUT / f"{name}.json").write_text(json.dumps(summary, indent=1, ensure_ascii=False), encoding="utf-8")
    model.process.stdin.close()
    model.process.wait()


if __name__ == "__main__":
    main()
