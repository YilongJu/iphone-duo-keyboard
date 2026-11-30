"""Writes the training text and the held-out text, with no test clause inside.

Reads build/zh-lm/data/work/train.candidates.jsonl and heldout.candidates.jsonl (from
prepare_corpus.py) and the case files, and writes build/zh-lm/data/:
- train.txt: one document per line, in Simplified Chinese. The messages of a dialogue, or the
  paragraphs of an article or a page, are joined by a tab. The lines are in a fixed hash order,
  so the styles are mixed and any first N lines are a fair sample.
- heldout.txt: the same format, about 1 million characters, for perplexity.
- train.index.tsv, heldout.index.tsv: per line of the text file: line number (from 1), style,
  source, document id, hash group id and characters.
- work/leak-patterns.txt: the clauses that must not appear in either text, one per line, for
  check_leakage.sh.

A leak pattern is the intended text of 8 or more characters of a case in
scripts/zh-lm/data/cases/zh-context.{dev,test}.jsonl or in
scripts/typing-evaluation/cases/pinyin.{dev,test}.jsonl (the Tatoeba cases). A document that holds
a leak pattern is left out. A held-out document is also left out when it shares a line of 20 or
more characters with the training text.

Usage, from the worktree root:
    uv run --no-project --with pyahocorasick python -I -X utf8 scripts/zh-lm/data/write_training_text.py
"""
import collections
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]

import ahocorasick

DATA = ROOT / "build" / "zh-lm" / "data"
WORK = DATA / "work"
CASE_FILES = {
    "zh-context": [HERE / "cases" / f"zh-context.{split}.jsonl" for split in ("dev", "test")],
    "tatoeba": [ROOT / "scripts" / "typing-evaluation" / "cases" / f"pinyin.{split}.jsonl" for split in ("dev", "test")],
}
LEAK_MINIMUM_LENGTH = 8
SHARED_LINE_MINIMUM = 20


def leak_patterns() -> dict[str, str]:
    """Each pattern with the case set it comes from."""
    patterns = {}
    for origin, paths in CASE_FILES.items():
        for path in paths:
            with open(path, encoding="utf-8") as handle:
                for row in handle:
                    text = json.loads(row)["intended"]
                    if len(text) >= LEAK_MINIMUM_LENGTH:
                        patterns.setdefault(text, origin)
    return patterns


def line_key(line: str) -> bytes:
    return hashlib.sha1(line.encode("utf-8")).digest()[:12]


def main():
    patterns = leak_patterns()
    automaton = ahocorasick.Automaton()
    for text, origin in patterns.items():
        automaton.add_word(text, (text, origin))
    automaton.make_automaton()
    (WORK / "leak-patterns.txt").write_text("".join(text + "\n" for text in sorted(patterns)), encoding="utf-8", newline="\n")
    print(f"{len(patterns)} leak patterns: {dict(collections.Counter(patterns.values()))}")

    stats = collections.defaultdict(collections.Counter)
    train_lines = set()
    for split in ("train", "heldout"):
        documents = []
        with open(WORK / f"{split}.candidates.jsonl", encoding="utf-8") as handle:
            for row in handle:
                document = json.loads(row)
                found = {match for _, match in automaton.iter(document["text"])}
                if found:
                    for origin in {origin for _, origin in found}:
                        stats[split][f"left out: holds a {origin} clause"] += 1
                    stats[split]["left out documents"] += 1
                    stats[split]["left out chars"] += document["chars"]
                    continue
                lines = document["text"].split("\t")
                if split == "heldout" and any(len(line) >= SHARED_LINE_MINIMUM and line_key(line) in train_lines for line in lines):
                    stats[split]["left out: shares a line with train"] += 1
                    stats[split]["left out documents"] += 1
                    stats[split]["left out chars"] += document["chars"]
                    continue
                if split == "train":
                    train_lines.update(line_key(line) for line in lines if len(line) >= SHARED_LINE_MINIMUM)
                documents.append(document)
        documents.sort(key=lambda document: document["pick"])
        with open(DATA / f"{split}.txt", "w", encoding="utf-8", newline="\n") as text_file, \
                open(DATA / f"{split}.index.tsv", "w", encoding="utf-8", newline="\n") as index_file:
            index_file.write("line\tstyle\tsource\tdoc_id\tgroup_id\tchars\n")
            for number, document in enumerate(documents, start=1):
                if "\n" in document["text"]:
                    raise ValueError(f"newline inside {document['source']}:{document['doc_id']}")
                text_file.write(document["text"] + "\n")
                index_file.write(f"{number}\t{document['style']}\t{document['source']}\t{document['doc_id']}\t{document['group_id']}\t{document['chars']}\n")
                stats[split][f"{document['style']} documents"] += 1
                stats[split][f"{document['style']} chars"] += document["chars"]
                stats[split][f"{document['style']} {document['source']} chars"] += document["chars"]
                stats[split]["documents"] += 1
                stats[split]["chars"] += document["chars"]
        size = (DATA / f"{split}.txt").stat().st_size
        print(f"wrote {split}.txt: {size} bytes; {dict(sorted(stats[split].items()))}")
    (WORK / "write-stats.json").write_text(json.dumps(stats, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")


if __name__ == "__main__":
    main()
