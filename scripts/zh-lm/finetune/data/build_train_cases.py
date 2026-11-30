"""Builds the training cases for the fine-tune of the Chinese re-ranking models.

The cases follow the benchmark cases, and the script imports the same functions, so the rules stay
the same:
- zh-context style: scripts/zh-lm/data/build_context_cases.py (clauses, context, slips). The
  clauses come from the documents of build/zh-lm/data/train.txt (the training split of
  prepare_corpus.py), in the fixed hash order of that file.
- Tatoeba style (no context): scripts/typing-evaluation/build_pinyin_cases.py. The clauses come
  from the same Tatoeba export (CC BY 2.0 FR). A clause is left out when its sentence gave a case
  of pinyin.dev.jsonl or pinyin.test.jsonl.

Each base clause gives one clean case, one case per slip type and one fuzzy-sound case, as in the
benchmark. Pinyin shorter than 5 letters gets the clean case only.

Differences from the benchmark sets, all on purpose:
- Length shares. zh-context style: 25% with 2-3 characters, 37.5% with 4-7, 37.5% with 8-20
  (the benchmark uses 20/40/40). Tatoeba style: 40% / 35% / 25% (the benchmark uses 20/40/40).
  Short readings of 2-3 characters without context are the known weak spot, so they get more cases.
- The benchmark leaves out a clause of 8 or more characters that appears in more than 5 training
  documents. That rule keeps the benchmark away from the training text, so it does not apply here.

Leakage rules (scripts/zh-lm/finetune/data/check_leakage.py checks them again on the output):
- No case has an intended text equal to the intended text of a dev or test case (zh-context and
  Tatoeba), compared before and after normalize() of scripts/typing-evaluation/score.py.
- No case has a context longer than 6 characters equal to the context of a dev or test case.
- An intended text is used once in all the training cases (training and validation together).

Validation split: the base clauses are put in a fixed random order, and whole base clauses go to
the validation split until it holds 2,000 cases. The last base clause is cut at 2,000 cases, and
its cut cases are not used anywhere. The rest is the training split.

Outputs, in build/zh-lm/finetune/data/:
- train_cases.jsonl, train_val_cases.jsonl: the cases, with the fields of the benchmark case files.
- train_cases.summary.json: the counts.
- train-ATTRIBUTION.tsv, train-NOTICE.txt: the source and licence of each base clause.

Usage, from the worktree root (run it inside cpu_lock.py run, see scripts/zh-lm/finetune/README.md):
    uv run --no-project --with pypinyin --with opencc-python-reimplemented --with pyahocorasick python -I -X utf8 scripts/zh-lm/finetune/data/build_train_cases.py
"""
import bz2
import collections
import json
import random
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
sys.path.insert(0, str(ROOT / "scripts" / "zh-lm" / "data"))
sys.path.insert(0, str(ROOT / "scripts" / "typing-evaluation"))

from opencc import OpenCC

import build_context_cases as bcc
import build_pinyin_cases as bp
import zh_text as zt
from score import normalize

DATA = ROOT / "build" / "zh-lm" / "data"
OUTPUT = ROOT / "build" / "zh-lm" / "finetune" / "data"
TATOEBA = Path(r"D:\Github\iphone-duo-keyboard\build\typing-evaluation\cmn_sentences.tsv.bz2")
BENCH_CASES = {
    "zh-context.dev": ROOT / "scripts" / "zh-lm" / "data" / "cases" / "zh-context.dev.jsonl",
    "zh-context.test": ROOT / "scripts" / "zh-lm" / "data" / "cases" / "zh-context.test.jsonl",
    "tatoeba.dev": ROOT / "scripts" / "typing-evaluation" / "cases" / "pinyin.dev.jsonl",
    "tatoeba.test": ROOT / "scripts" / "typing-evaluation" / "cases" / "pinyin.test.jsonl",
}

CONTEXT_STYLE_QUOTAS = {"chat": 5400, "web": 2160, "news": 1620, "wiki": 1620}
CONTEXT_LENGTH_SHARES = {"2-3": 0.25, "4-7": 0.375, "8-20": 0.375}
CONTEXT_SHARE = bcc.CONTEXT_SHARE
TATOEBA_BINS = [("2-3", 2, 3, 1110), ("4-7", 4, 7, 970), ("8-20", 8, 20, 690)]
VALIDATION_CASES = 2000
CONTEXT_LEAK_MINIMUM = 7  # a context of 7 or more characters must not equal a benchmark context
POOL_FACTOR = 5  # the pool of each stratum holds this many distinct texts per wanted clause


def read_jsonl(path: Path) -> list[dict]:
    with open(path, encoding="utf-8") as handle:
        return [json.loads(line) for line in handle]


def benchmark_rules() -> tuple[set[str], set[str], set[str]]:
    """Intended texts, long contexts and Tatoeba sentence ids of the dev and test cases."""
    texts, contexts, sentences = set(), set(), set()
    for name, path in BENCH_CASES.items():
        for case in read_jsonl(path):
            texts.add(case["intended"])
            texts.add(normalize("pinyin", case["intended"]))
            context = case.get("context", "")
            if len(context) >= CONTEXT_LEAK_MINIMUM:
                contexts.add(context)
            if name.startswith("tatoeba"):
                source, _, sentence_id = case["source"].partition(":")
                if source != "tatoeba":
                    raise SystemExit(f"{case['id']}: source {case['source']} is not a Tatoeba sentence")
                sentences.add(sentence_id)
    return texts, contexts, sentences


def check_pinyin_version(valid: set[str]):
    """The installed pypinyin must give the Pinyin of the benchmark cases."""
    wrong = []
    for path in BENCH_CASES.values():
        for case in read_jsonl(path):
            if case["category"] != "clean":
                continue
            syllables = bp.to_syllables(case["intended"], valid)
            if syllables is None or " ".join(syllables) != case["intended_pinyin"]:
                wrong.append((case["id"], case["intended_pinyin"], syllables))
    if wrong:
        raise SystemExit(f"pypinyin gives other Pinyin for {len(wrong)} benchmark clauses, e.g. {wrong[:3]}")


def context_quotas() -> dict[tuple[str, str, bool], int]:
    wanted = {}
    for style, total in CONTEXT_STYLE_QUOTAS.items():
        for bin_name, share in CONTEXT_LENGTH_SHARES.items():
            count = round(total * share)
            with_context = round(count * CONTEXT_SHARE)
            wanted[(style, bin_name, True)] = with_context
            wanted[(style, bin_name, False)] = count - with_context
    return wanted


def tatoeba_pool(valid, to_simplified, banned_texts, banned_sentences, counts) -> list[dict]:
    """The Tatoeba clauses, read as load_clauses() of build_pinyin_cases.py reads them."""
    pool = []
    seen = set()
    with bz2.open(TATOEBA, "rt", encoding="utf-8") as lines:
        for line in lines:
            sentence_id, _, text = line.rstrip("\n").split("\t", 2)
            for clause in bp.CLAUSE.findall(text):
                if not 2 <= len(clause) <= 20 or clause in seen:
                    continue
                seen.add(clause)
                if to_simplified.convert(clause) != clause:
                    continue
                syllables = bp.to_syllables(clause, valid)
                if syllables is None:
                    continue
                if sentence_id in banned_sentences:
                    counts["tatoeba: left out, sentence of a dev or test case"] += 1
                    continue
                if clause in banned_texts or normalize("pinyin", clause) in banned_texts:
                    counts["tatoeba: left out, intended text of a dev or test case"] += 1
                    continue
                pool.append({"text": clause, "syllables": syllables, "source": f"tatoeba:{sentence_id}"})
    return pool


def context_pool(valid, to_simplified, banned_texts, banned_contexts, counts) -> list[dict]:
    """Candidate clauses of train.txt, read until each stratum holds POOL_FACTOR times its quota."""
    wanted = context_quotas()
    limit = {key: count * POOL_FACTOR for key, count in wanted.items()}
    texts = collections.defaultdict(set)
    styles = {style for style, _, _ in wanted}
    full = lambda key: len(texts[key]) >= limit[key]
    found = []
    documents = 0
    with open(DATA / "train.txt", encoding="utf-8") as text_file, open(DATA / "train.index.tsv", encoding="utf-8") as index_file:
        header = index_file.readline().rstrip("\n").split("\t")
        if header != ["line", "style", "source", "doc_id", "group_id", "chars"]:
            raise SystemExit(f"unexpected header of train.index.tsv: {header}")
        for text, index_row in zip(text_file, index_file):
            number, style, source, doc_id, _, _ = index_row.rstrip("\n").split("\t")
            documents += 1
            if style not in styles:
                raise SystemExit(f"train.txt line {number}: unknown style {style}")
            if all(full(key) for key in wanted if key[0] == style):
                if all(full(key) for key in wanted):
                    break
                continue
            taken_here = collections.Counter()
            for line in text.rstrip("\n").split("\t"):
                if style != "chat" and not zt.is_prose_line(line):
                    continue
                for start, end in zt.clause_spans(line):
                    clause = line[start:end]
                    key = (style, bcc.length_bin(end - start), bool(line[:start].strip()))
                    if full(key):
                        continue
                    if clause in banned_texts or normalize("pinyin", clause) in banned_texts:
                        counts["zh-context: left out, intended text of a dev or test case"] += 1
                        continue
                    if to_simplified.convert(clause) != clause:
                        continue
                    syllables = bp.to_syllables(clause, valid)
                    if syllables is None:
                        continue
                    context, segments = zt.context_before(line, start)
                    if bool(context) != key[2]:
                        raise SystemExit(f"train.txt line {number}: context test disagrees for {clause}")
                    if to_simplified.convert(context) != context:
                        continue
                    if len(context) >= CONTEXT_LEAK_MINIMUM and context in banned_contexts:
                        counts["zh-context: left out, context of a dev or test case"] += 1
                        continue
                    # A text counts toward the full pool only for the first PER_DOCUMENT_LIMIT clauses
                    # of a document in a stratum, because pick takes at most that many per document.
                    if clause not in texts[key] and taken_here[key] < bcc.PER_DOCUMENT_LIMIT:
                        texts[key].add(clause)
                        taken_here[key] += 1
                    found.append({"text": clause, "syllables": syllables, "context": context, "segments": segments,
                                  "style": style, "source": f"{source}:{doc_id}"})
    short = {key: len(texts[key]) for key in wanted if not full(key)}
    if short:
        raise SystemExit(f"train.txt ran out before the pools were full: {short}")
    counts["zh-context: train.txt documents read"] = documents
    return found


def pick_context(pool: list[dict], used_texts: set[str]) -> list[dict]:
    """pick() of build_context_cases.py with the training quotas."""
    strata = collections.defaultdict(list)
    for candidate in pool:
        strata[(candidate["style"], bcc.length_bin(len(candidate["text"])), bool(candidate["context"]))].append(candidate)
    per_document = collections.Counter()
    chosen = []
    for key, wanted in context_quotas().items():
        style, bin_name, has_context = key
        options = list(strata[key])
        random.Random(f"{zt.SEED}-train-{style}-{bin_name}-{has_context}").shuffle(options)
        taken = []
        for candidate in options:
            if len(taken) == wanted:
                break
            if per_document[candidate["source"]] >= bcc.PER_DOCUMENT_LIMIT or candidate["text"] in used_texts:
                continue
            per_document[candidate["source"]] += 1
            used_texts.add(candidate["text"])
            taken.append(candidate)
        if len(taken) < wanted:
            raise SystemExit(f"train {key}: only {len(taken)} clauses from {len(options)} candidates, wanted {wanted}")
        chosen.extend(dict(candidate, length_bin=bin_name) for candidate in taken)
    return chosen


def split_validation(cases: list[dict]) -> tuple[list[dict], list[dict], int]:
    groups = collections.OrderedDict()
    for case in cases:
        base = case.get("twin", case["id"])
        groups.setdefault(base, []).append(case)
    for base, group in groups.items():
        if group[0]["id"] != base or group[0]["category"] != "clean":
            raise SystemExit(f"base clause {base} does not start with its clean case")
    order = list(groups)
    random.Random(f"{zt.SEED}-train-validation").shuffle(order)
    validation, validation_bases, dropped = [], set(), 0
    for base in order:
        if len(validation) >= VALIDATION_CASES:
            break
        room = VALIDATION_CASES - len(validation)
        validation.extend(groups[base][:room])
        dropped += max(0, len(groups[base]) - room)
        validation_bases.add(base)
    training = [case for base in groups if base not in validation_bases for case in groups[base]]
    return training, validation, dropped


def counts_of(cases: list[dict]) -> dict:
    def tally(field):
        return dict(sorted(collections.Counter(field(case) for case in cases).items()))
    return {
        "cases": len(cases),
        "base_clauses": sum(1 for case in cases if case["category"] == "clean"),
        "by_style": tally(lambda case: case.get("style", "tatoeba")),
        "by_category": tally(lambda case: case["category"]),
        "by_length_bin": tally(lambda case: case["length_bin"]),
        "by_context": tally(lambda case: "with context" if case.get("context") else "without context"),
        "by_style_length_context": tally(lambda case: f"{case.get('style', 'tatoeba')} {case['length_bin']} "
                                         f"{'with' if case.get('context') else 'without'} context"),
    }


def attribution_rows(sources: set[str]) -> list[str]:
    urls = {}
    with open(DATA / "work" / "fineweb2-urls.tsv", encoding="utf-8") as handle:
        for row in handle:
            doc_id, url, collection = row.rstrip("\n").split("\t")
            urls[doc_id] = (url, collection)
    rows = ["source\taddress\tlicence\n"]
    for source in sorted(sources):
        if source.startswith("tatoeba:"):
            sentence_id = source.partition(":")[2]
            rows.append(f"{source}\thttps://tatoeba.org/sentences/show/{sentence_id}\tCC BY 2.0 FR (Tatoeba contributors)\n")
        else:
            rows.append(f"{source}\t" + "\t".join(bcc.attribution(source, urls)) + "\n")
    return rows


NOTICE = """train_cases.jsonl and train_val_cases.jsonl

  Built by scripts/zh-lm/finetune/data/build_train_cases.py. Each case names its source in the
  field `source`. train-ATTRIBUTION.tsv gives, for each source, its address and its licence.

  - A source that starts with "tatoeba:" is a sentence of the Tatoeba Mandarin export
    (downloads.tatoeba.org/exports/per_language/cmn/cmn_sentences.tsv.bz2), by the Tatoeba
    contributors, under CC BY 2.0 FR.
  - A source that starts with "lccc:" is a message of a Weibo dialogue of LCCC-base, MIT license,
    github.com/thu-coai/CDial-GPT (Hub mirror huggingface.co/datasets/silver/lccc).
  - A source that starts with "kdconv:" or "crosswoz:" is a message of KdConv or CrossWOZ, both under
    the Apache License 2.0, github.com/thu-coai.
  - A source that starts with "wikipedia:" is a paragraph of a Chinese Wikipedia article (dump of
    2023-11-01), CC BY-SA 4.0, by the Wikipedia contributors.
  - A source that starts with "fineweb2:" is a paragraph of a web page of FineWeb-2 or FineWeb2-HQ,
    ODC-BY 1.0. The text of a page belongs to its site.

  The text was changed: Traditional characters of train.txt were converted to Simplified with
  OpenCC, a case keeps at most 60 characters before the clause and the clause, and the clause is
  turned into Pinyin letters with or without a slip. The files are under CC BY-SA 4.0, because
  they hold CC BY-SA text.
"""


def main():
    valid = bp.standard_syllables()
    check_pinyin_version(valid)
    print("pypinyin gives the Pinyin of every clean benchmark case", flush=True)
    to_simplified = OpenCC("t2s")
    banned_texts, banned_contexts, banned_sentences = benchmark_rules()
    print(f"benchmark rules: {len(banned_texts)} intended texts (raw and normalized), {len(banned_contexts)} contexts "
          f"of {CONTEXT_LEAK_MINIMUM}+ characters, {len(banned_sentences)} Tatoeba sentences", flush=True)
    counts = collections.Counter()
    used_texts = set()

    pool = tatoeba_pool(valid, to_simplified, banned_texts, banned_sentences, counts)
    print(f"tatoeba pool: {len(pool)} clauses, per bin "
          f"{dict(collections.Counter(bcc.length_bin(len(c['text'])) for c in pool))}", flush=True)
    bp.LENGTH_BINS = TATOEBA_BINS  # build_half() reads its base clause counts from this list
    tatoeba_cases = bp.build_half("train", pool, valid)
    used_texts.update(case["intended"] for case in tatoeba_cases)

    pool = context_pool(valid, to_simplified, banned_texts, banned_contexts, counts)
    print(f"zh-context pool: {len(pool)} candidate clauses", flush=True)
    clauses = pick_context(pool, used_texts)
    context_cases = bcc.build_cases("train", clauses, valid)

    training, validation, dropped = split_validation(tatoeba_cases + context_cases)
    counts["validation: cases cut from the last base clause"] = dropped
    OUTPUT.mkdir(parents=True, exist_ok=True)
    for name, cases in (("train_cases.jsonl", training), ("train_val_cases.jsonl", validation)):
        with open(OUTPUT / name, "w", encoding="utf-8", newline="\n") as handle:
            for case in cases:
                handle.write(json.dumps(case, ensure_ascii=False) + "\n")
        print(f"wrote {name}: {len(cases)} cases", flush=True)
    summary = {"rules": {"context_style_quotas": CONTEXT_STYLE_QUOTAS, "context_length_shares": CONTEXT_LENGTH_SHARES,
                         "context_share": CONTEXT_SHARE, "tatoeba_bins": TATOEBA_BINS, "validation_cases": VALIDATION_CASES,
                         "context_leak_minimum_characters": CONTEXT_LEAK_MINIMUM},
               "counts": dict(counts), "train": counts_of(training), "validation": counts_of(validation)}
    (OUTPUT / "train_cases.summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    sources = {case["source"] for case in training + validation}
    (OUTPUT / "train-ATTRIBUTION.tsv").write_text("".join(attribution_rows(sources)), encoding="utf-8", newline="\n")
    (OUTPUT / "train-NOTICE.txt").write_text(NOTICE, encoding="utf-8", newline="\n")
    print(json.dumps(summary, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
