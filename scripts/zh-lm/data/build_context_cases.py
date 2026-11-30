"""Builds the Pinyin context cases in cases/zh-context.dev.jsonl and cases/zh-context.test.jsonl.

One case holds the text before the cursor (`context`), the clause the person types next
(`intended`), its toneless Pinyin (`intended_pinyin`) and the letters typed (`typed`). A keyboard
gets `context` and `typed` and must produce `intended` as its first candidate.

The rules follow scripts/typing-evaluation/build_pinyin_cases.py, and this script imports its
functions so the rules stay the same:
- A clause is a run of 2 to 20 Chinese characters with a boundary mark on each side
  (zh_text.clause_spans). It is kept when the OpenCC Traditional-to-Simplified conversion leaves
  it unchanged, and when every pypinyin reading is a standard syllable, not in NOT_TYPED and not
  in TWO_SPELLINGS.
- Each base clause gives one clean case and one case per slip type, made with
  scripts/typing-evaluation/keyboard_noise.py, plus a fuzzy-sound case. Pinyin shorter than
  SLIP_MINIMUM_LETTERS gets the clean case only. A slip case names its clean case in `twin`.

Rules added for the context:
- `context` comes from the same message (chat) or the same paragraph (news, wiki, web): up to 3
  clauses or sentences before the clause and up to 60 characters (zh_text.context_before). An
  iOS keyboard reads only the text of the current field, so earlier messages of a dialogue are
  not part of the context. The context must also be unchanged by the OpenCC conversion.
- In news, wiki and web text, a clause comes only from a paragraph with a sentence end mark and at
  least 20 Chinese characters.
- Base clauses per split: chat 1000, web 400, news 300, wiki 300. Inside each style, 20% have 2-3
  characters, 40% have 4-7 and 40% have 8-20, and 3 of every 4 have a context.
- At most 2 base clauses come from one document, and an intended text is used once per split.
- A clause of 8 or more characters that appears in more than LEAK_DOCUMENT_LIMIT of the picked
  training and held-out documents is a set phrase, and it is not used. write_training_text.py
  removes the documents that hold any clause that is used.

Dev and test come from different documents: prepare_corpus.py puts each document into one split
by a hash of its source and id, with the seed zh_text.SEED.

Usage, from the worktree root:
    uv run --no-project --with pypinyin --with opencc-python-reimplemented --with pyahocorasick python -I -X utf8 scripts/zh-lm/data/build_context_cases.py
"""
import collections
import json
import random
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "scripts" / "typing-evaluation"))

import ahocorasick
from opencc import OpenCC

import build_pinyin_cases as bp
import keyboard_noise as noise
import zh_text as zt

WORK = ROOT / "build" / "zh-lm" / "data" / "work"
OUTPUT_DIR = HERE / "cases"

SEED = zt.SEED
STYLE_QUOTAS = {"chat": 1000, "web": 400, "news": 300, "wiki": 300}
LENGTH_BINS = [("2-3", 2, 3, 0.2), ("4-7", 4, 7, 0.4), ("8-20", 8, 20, 0.4)]
CONTEXT_SHARE = 0.75
PER_DOCUMENT_LIMIT = 2
LEAK_MINIMUM_LENGTH = 8
LEAK_DOCUMENT_LIMIT = 5


def quotas() -> dict[tuple[str, str, bool], int]:
    """Base clauses wanted per (style, length bin, has context)."""
    wanted = {}
    for style, total in STYLE_QUOTAS.items():
        for name, _, _, share in LENGTH_BINS:
            count = round(total * share)
            with_context = round(count * CONTEXT_SHARE)
            wanted[(style, name, True)] = with_context
            wanted[(style, name, False)] = count - with_context
    return wanted


def length_bin(length: int) -> str:
    for name, shortest, longest, _ in LENGTH_BINS:
        if shortest <= length <= longest:
            return name
    raise ValueError(length)


def candidates(split: str, valid: set[str], to_simplified) -> list[dict]:
    found = []
    with open(WORK / f"docs.{split}.jsonl", encoding="utf-8") as handle:
        for line_number, row in enumerate(handle):
            document = json.loads(row)
            style = document["style"]
            for line in document["lines"]:
                if style != "chat" and not zt.is_prose_line(line):
                    continue
                for start, end in zt.clause_spans(line):
                    clause = line[start:end]
                    if to_simplified.convert(clause) != clause:
                        continue
                    syllables = bp.to_syllables(clause, valid)
                    if syllables is None:
                        continue
                    context, segments = zt.context_before(line, start)
                    if to_simplified.convert(context) != context:
                        continue
                    found.append({
                        "text": clause, "syllables": syllables, "context": context, "segments": segments,
                        "style": style, "source": f"{document['source']}:{document['doc_id']}",
                    })
    return found


def training_hits(patterns: set[str]) -> collections.Counter:
    """How many picked training and held-out documents hold each pattern."""
    automaton = ahocorasick.Automaton()
    for pattern in patterns:
        automaton.add_word(pattern, pattern)
    automaton.make_automaton()
    hits = collections.Counter()
    for name in ("train.candidates.jsonl", "heldout.candidates.jsonl"):
        with open(WORK / name, encoding="utf-8") as handle:
            for row in handle:
                text = json.loads(row)["text"]
                for pattern in {match for _, match in automaton.iter(text)}:
                    hits[pattern] += 1
    return hits


def pick(split: str, pool: list[dict], hits: collections.Counter) -> list[dict]:
    """Picks the base clauses of one split, stratum by stratum, in a fixed order."""
    strata = collections.defaultdict(list)
    for candidate in pool:
        length = len(candidate["text"])
        if length >= LEAK_MINIMUM_LENGTH and hits[candidate["text"]] > LEAK_DOCUMENT_LIMIT:
            continue
        strata[(candidate["style"], length_bin(length), bool(candidate["context"]))].append(candidate)
    per_document = collections.Counter()
    used_texts = set()
    chosen = []
    for key, wanted in quotas().items():
        style, bin_name, has_context = key
        options = list(strata[key])
        random.Random(f"{SEED}-{split}-{style}-{bin_name}-{has_context}").shuffle(options)
        taken = []
        for candidate in options:
            if len(taken) == wanted:
                break
            if per_document[candidate["source"]] >= PER_DOCUMENT_LIMIT or candidate["text"] in used_texts:
                continue
            per_document[candidate["source"]] += 1
            used_texts.add(candidate["text"])
            taken.append(candidate)
        if len(taken) < wanted:
            raise SystemExit(f"{split} {key}: only {len(taken)} clauses from {len(options)} candidates, wanted {wanted}")
        chosen.extend(dict(candidate, length_bin=bin_name) for candidate in taken)
    return chosen


def build_cases(split: str, clauses: list[dict], valid: set[str]) -> list[dict]:
    cases = []
    slip_makers = dict(noise.LETTER_OPERATORS)
    slip_makers["two_errors"] = lambda letters, rng: noise.two_errors(letters, rng, minimum_gap=5)
    numbers = collections.Counter()
    for clause in clauses:
        stratum = (clause["style"], clause["length_bin"])
        number = numbers[stratum]
        numbers[stratum] += 1
        rng = random.Random(f"{SEED}-{split}-{clause['style']}-{clause['length_bin']}-{number}")
        letters = "".join(clause["syllables"])
        base_id = f"zhctx-{split}-{clause['style']}-{clause['length_bin']}-{number:04d}"

        def add(category, typed, twin):
            case = {
                "id": f"{base_id}-{category}", "split": split, "category": category, "style": clause["style"],
                "length_bin": clause["length_bin"], "context": clause["context"],
                "context_segments": clause["segments"], "typed": typed, "intended": clause["text"],
                "intended_pinyin": " ".join(clause["syllables"]),
                "typed_parses_exactly": bp.parses_exactly(typed, valid), "source": clause["source"],
            }
            if twin is not None:
                case["twin"] = twin
            cases.append(case)

        add("clean", letters, None)
        clean_id = cases[-1]["id"]
        if len(letters) < bp.SLIP_MINIMUM_LETTERS:
            continue
        for category, maker in slip_makers.items():
            typed = maker(letters, rng)
            if typed is not None and typed != letters:
                add(category, typed, clean_id)
        typed = bp.fuzzy_sound(clause["syllables"], rng, valid)
        if typed is not None:
            add("fuzzy_sound", typed, clean_id)
    return cases


def attribution(source: str, urls: dict[str, str]) -> tuple[str, str]:
    """The address and the licence of one case source."""
    name, _, doc_id = source.partition(":")
    if name == "lccc":
        file, _, number = doc_id.partition(":")
        return f"https://huggingface.co/datasets/silver/lccc lccc_base_{file}.jsonl.gz line {int(number) + 1}", "MIT (LCCC, github.com/thu-coai/CDial-GPT)"
    if name == "kdconv":
        domain, split, number = doc_id.split("-")
        return f"https://huggingface.co/datasets/thu-coai/kdconv {domain}/{split}.json dialogue {number}", "Apache-2.0 (KdConv, github.com/thu-coai/KdConv)"
    if name == "crosswoz":
        return f"https://huggingface.co/datasets/GEM/CrossWOZ data.zip dialogue {doc_id}", "Apache-2.0 (CrossWOZ, github.com/thu-coai/CrossWOZ)"
    if name == "wikipedia":
        return f"https://zh.wikipedia.org/wiki?curid={doc_id}", "CC BY-SA 4.0 (Wikipedia contributors, dump of 2023-11-01)"
    if name == "fineweb2":
        url, collection = urls[doc_id]
        dataset = "FineWeb2-HQ, epfml/FineWeb2-HQ" if collection == "fineweb2-hq" else "FineWeb-2, HuggingFaceFW/fineweb-2"
        return url, f"ODC-BY 1.0 ({dataset}); the page text belongs to its site"
    raise ValueError(source)


def write_attribution(sources: set[str]):
    urls = {}
    with open(WORK / "fineweb2-urls.tsv", encoding="utf-8") as handle:
        for row in handle:
            doc_id, url, collection = row.rstrip("\n").split("\t")
            urls[doc_id] = (url, collection)
    path = OUTPUT_DIR / "zh-context-ATTRIBUTION.tsv"
    rows = ["source\taddress\tlicence\n"] + [f"{source}\t" + "\t".join(attribution(source, urls)) + "\n" for source in sorted(sources)]
    path.write_text("".join(rows), encoding="utf-8", newline="\n")
    print(f"wrote {path.relative_to(ROOT)}: {len(rows) - 1} sources")


def main():
    valid = bp.standard_syllables()
    to_simplified = OpenCC("t2s")
    pools = {split: candidates(split, valid, to_simplified) for split in ("dev", "test")}
    for split, pool in pools.items():
        counts = collections.Counter((c["style"], length_bin(len(c["text"])), bool(c["context"])) for c in pool)
        print(f"{split}: {len(pool)} candidate clauses; per stratum: {dict(sorted(counts.items()))}")
    long_texts = {c["text"] for pool in pools.values() for c in pool if len(c["text"]) >= LEAK_MINIMUM_LENGTH}
    hits = training_hits(long_texts)
    set_phrases = sum(1 for text in long_texts if hits[text] > LEAK_DOCUMENT_LIMIT)
    print(f"{len(long_texts)} long candidate texts; {sum(1 for t in long_texts if hits[t])} appear in a picked "
          f"training or held-out document; {set_phrases} appear in more than {LEAK_DOCUMENT_LIMIT} and are not used")
    OUTPUT_DIR.mkdir(exist_ok=True)
    sources = set()
    for split in ("dev", "test"):
        clauses = pick(split, pools[split], hits)
        sources.update(clause["source"] for clause in clauses)
        cases = build_cases(split, clauses, valid)
        path = OUTPUT_DIR / f"zh-context.{split}.jsonl"
        path.write_text("".join(json.dumps(case, ensure_ascii=False) + "\n" for case in cases), encoding="utf-8", newline="\n")
        lengths = [len(case["typed"]) for case in cases]
        with_context = sum(1 for clause in clauses if clause["context"])
        print(f"wrote {path.relative_to(ROOT)}: {len(cases)} cases from {len(clauses)} base clauses "
              f"({with_context} with a context), typed length {min(lengths)} to {max(lengths)} letters")
        print("  base clauses per style:", dict(collections.Counter(clause["style"] for clause in clauses)))
        print("  base clauses per source:", dict(collections.Counter(clause["source"].split(":")[0] for clause in clauses)))
        for category in dict.fromkeys(case["category"] for case in cases):
            group = [case for case in cases if case["category"] == category]
            exact = sum(case["typed_parses_exactly"] for case in group)
            print(f"  {category:24s} {len(group):4d}   typed is valid Pinyin in {exact:4d}   e.g. {group[-1]['context'][-12:]}|{group[-1]['typed']} -> {group[-1]['intended']}")
    write_attribution(sources)


if __name__ == "__main__":
    main()
