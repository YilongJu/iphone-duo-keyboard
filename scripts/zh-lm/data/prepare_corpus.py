"""Cleans the downloaded sources and puts every document into one split.

Reads build/zh-lm/data/raw/ (written by download_sources.py) and writes build/zh-lm/data/work/:
- docs.dev.jsonl, docs.test.jsonl: the documents of the dev and test splits, with their lines as
  the source wrote them (only cleaned), for build_context_cases.py.
- train.candidates.jsonl, heldout.candidates.jsonl: the documents picked for training and for the
  held-out perplexity text, with their lines converted to Simplified Chinese by OpenCC and joined
  by a tab. write_training_text.py removes leaking documents from these and writes the final files.
- prepare-stats.json: counts per source.

Steps, in order:
1. Read each source and clean its lines (rules below).
2. Drop a document whose Traditional share is 2% or more, and an exact copy of an earlier
   document of the same source.
3. Put the document into a split by a hash of its source and document id (zh_text.split_of).
   LCCC has many dialogues on the same Weibo post, so an LCCC dialogue is hashed by its first
   message: all dialogues of one post go to one split.
4. Pick training and held-out documents by a second hash, in hash order, until the character
   budget of each style is full.

Cleaning rules per source:
- LCCC: remove the word-segmentation spaces.
- Wikipedia: resolve the variant markup, remove brackets left empty by dropped templates, keep
  lines with at least 8 Chinese characters and a Chinese punctuation mark (this drops headings,
  lists and category lines); then drop an article with fewer than 200 Chinese characters.
- FineWeb2-HQ and FineWeb-2: a page of a news site (zh_text.is_news_url) has the style "news",
  any other page the style "web". Web pages come only from FineWeb2-HQ, because plain FineWeb-2
  holds much machine-written ad text; plain FineWeb-2 gives only news pages. Keep pages from 2018
  or later; drop a page with two or more spam words, or with less than half Chinese characters, or
  with fewer than 100 Chinese characters; keep lines with at least 5 Chinese characters and no spam
  word, and only the first copy of a repeated line.

Usage, from the worktree root:
    uv run --no-project --with pyarrow --with opencc-python-reimplemented python -I -X utf8 scripts/zh-lm/data/prepare_corpus.py
"""
import collections
import gzip
import hashlib
import json
import sys
import zipfile
from multiprocessing import Pool
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import pyarrow.parquet as pq
from opencc import OpenCC

import zh_text as zt

ROOT = HERE.parents[2]
DATA = ROOT / "build" / "zh-lm" / "data"
RAW = DATA / "raw"
WORK = DATA / "work"

# The machine has 32 logical cores, the user works on it and other jobs run beside this one, so
# the pool uses 6 cores (about 19% of the machine).
WORKERS = 6
CHUNK = 2000
TRADITIONAL_MAXIMUM = 0.02
WEB_FIRST_DUMP = "CC-MAIN-2018"
WEB_MINIMUM_HAN = 100
WEB_MINIMUM_HAN_RATIO = 0.5
SPAM_WORD_MAXIMUM = 1
# Many articles of the Wikipedia file are one template sentence made by a bot, such as
# "X是法国奥恩省的一个市镇". An article with fewer Chinese characters than this is left out.
WIKI_MINIMUM_HAN = 200
# Training characters per style. Chat sources other than LCCC go in first, then LCCC fills the rest.
TRAIN_BUDGET = {"chat": 60_000_000, "wiki": 20_000_000, "news": 20_000_000, "web": 20_000_000}
HELDOUT_BUDGET = {"chat": 500_000, "wiki": 170_000, "news": 160_000, "web": 170_000}
CHAT_PRIORITY = {"kdconv": 0, "crosswoz": 0, "lccc": 1}

_to_simplified = None


def converter():
    global _to_simplified
    if _to_simplified is None:
        _to_simplified = OpenCC("t2s")
    return _to_simplified


def clean_wiki(text: str) -> list[str]:
    lines = []
    for raw in zt.resolve_variant_markup(text).split("\n"):
        line = zt.normalize_line(zt.remove_empty_brackets(raw))
        if zt.han_count(line) >= 8 and any(mark in line for mark in "，。；！？：、"):
            lines.append(line)
    return lines


def clean_web(text: str) -> list[str] | None:
    lines, seen = [], set()
    for raw in text.split("\n"):
        line = zt.normalize_line(raw)
        if zt.han_count(line) >= 5 and line not in seen and zt.spam_word_count(line) == 0:
            seen.add(line)
            lines.append(line)
    joined = "".join(lines)
    han = zt.han_count(joined)
    visible = len(joined.replace(" ", ""))
    if han < WEB_MINIMUM_HAN or han < WEB_MINIMUM_HAN_RATIO * visible:
        return None
    return lines


def finish(record: dict, lines: list[str]):
    """Applies steps 2 and 3 to one cleaned document. Returns (reason, document)."""
    lines = [line for line in lines if line]
    if not lines or zt.han_count("".join(lines)) == 0:
        return "empty", None
    joined = "\n".join(lines)
    converted = converter().convert(joined)
    if len(converted) != len(joined):
        # OpenCC t2s maps character to character, so the lengths match. A mismatch is a bug.
        raise ValueError(f"OpenCC changed the length of: {joined[:80]}")
    changed = sum(1 for a, b in zip(joined, converted) if a != b)
    if changed >= TRADITIONAL_MAXIMUM * zt.han_count(joined):
        return "traditional", None
    split = zt.split_of(record["source"], record["group_id"], record["style"])
    document = {
        "source": record["source"], "collection": record.get("collection", record["source"]),
        "doc_id": record["doc_id"], "group_id": record["group_id"], "style": record["style"], "split": split,
        "fingerprint": hashlib.sha1(joined.encode("utf-8")).hexdigest()[:16],
        "chars": sum(len(line) for line in lines),
    }
    if split in ("dev", "test"):
        document["lines"] = lines
    else:
        document["text"] = converted.replace("\n", "\t")
        document["pick"] = zt.uniform_of(record["source"], record["doc_id"])
    return "kept", document


def work(records: list[dict]) -> list[tuple[str, str, dict | None]]:
    return [(record.get("collection", record["source"]), *work_one(record)) for record in records]


def work_one(record: dict) -> tuple[str, dict | None]:
    source = record["source"]
    record["group_id"] = record["doc_id"]
    if source == "lccc":
        lines = [zt.normalize_line(zt.join_segmented(utterance)) for utterance in record["raw"]]
        if lines and lines[0]:
            record["group_id"] = hashlib.sha1(lines[0].encode("utf-8")).hexdigest()[:16]
    elif source in ("kdconv", "crosswoz"):
        lines = [zt.normalize_line(message) for message in record["raw"]]
    elif source == "wikipedia":
        lines = clean_wiki(record["raw"])
        if zt.han_count("".join(lines)) < WIKI_MINIMUM_HAN:
            return "stub article", None
    elif source == "fineweb2":
        if record["collection"] == "fineweb2" and record["style"] != "news":
            return "not a news page (web pages come from FineWeb2-HQ)", None
        if record["dump"] < WEB_FIRST_DUMP:
            return "before 2018", None
        if zt.spam_word_count(record["raw"]) > SPAM_WORD_MAXIMUM:
            return "spam", None
        lines = clean_web(record["raw"])
        if lines is None:
            return "short or few Chinese characters", None
    else:
        raise ValueError(source)
    return finish(record, lines)


def read_lccc():
    for name in ("train", "valid", "test"):
        with gzip.open(RAW / "lccc" / f"lccc_base_{name}.jsonl.gz", "rt", encoding="utf-8") as handle:
            for number, line in enumerate(handle):
                yield {"source": "lccc", "doc_id": f"{name}:{number}", "style": "chat", "raw": json.loads(line)}


def read_kdconv():
    for domain in ("film", "music", "travel"):
        for split in ("train", "dev", "test"):
            dialogues = json.loads((RAW / "kdconv" / f"{domain}-{split}.json").read_text(encoding="utf-8"))
            for number, dialogue in enumerate(dialogues):
                yield {"source": "kdconv", "doc_id": f"{domain}-{split}-{number}", "style": "chat",
                       "raw": [message["message"] for message in dialogue["messages"]]}


def read_crosswoz():
    with zipfile.ZipFile(RAW / "crosswoz" / "data.zip") as archive:
        for name in ("train.json", "val.json", "test.json"):
            dialogues = json.loads(archive.read(name).decode("utf-8"))
            for dialogue_id, dialogue in dialogues.items():
                yield {"source": "crosswoz", "doc_id": str(dialogue_id), "style": "chat",
                       "raw": [message["content"] for message in dialogue["messages"]]}


def read_wikipedia():
    table = pq.read_table(RAW / "wikipedia" / "20231101.zh-train-00002-of-00006.parquet", columns=["id", "text"])
    for row in table.to_pylist():
        yield {"source": "wikipedia", "doc_id": row["id"], "style": "wiki", "raw": row["text"]}


def read_fineweb():
    """FineWeb2-HQ first, then FineWeb-2. FineWeb2-HQ is a subset of FineWeb-2, so both share one
    id space and one source name, and a page read once is not read again."""
    seen = set()
    files = [
        ("fineweb2-hq", RAW / "fineweb2-hq" / "cmn_Hani-subset.parquet"),
        ("fineweb2", RAW / "fineweb2" / "data-cmn_Hani-test-000_00000.parquet"),
        ("fineweb2", RAW / "fineweb2" / "train-000_00000-subset.parquet"),
    ]
    for collection, path in files:
        parquet = pq.ParquetFile(path)
        for group in range(parquet.metadata.num_row_groups):
            for row in parquet.read_row_group(group, columns=["id", "dump", "url", "text"]).to_pylist():
                if row["id"] in seen:
                    continue
                seen.add(row["id"])
                style = "news" if zt.is_news_url(row["url"]) else "web"
                yield {"source": "fineweb2", "collection": collection, "doc_id": row["id"], "style": style,
                       "dump": row["dump"], "url": row["url"], "raw": row["text"]}


def chunks(records):
    batch = []
    for record in records:
        batch.append(record)
        if len(batch) == CHUNK:
            yield batch
            batch = []
    if batch:
        yield batch


def main():
    WORK.mkdir(parents=True, exist_ok=True)
    stats = collections.defaultdict(collections.Counter)
    pools = {"train": [], "heldout": []}
    fingerprints = set()
    outputs = {split: open(WORK / f"docs.{split}.jsonl", "w", encoding="utf-8", newline="\n") for split in ("dev", "test")}
    urls = open(WORK / "fineweb2-urls.tsv", "w", encoding="utf-8", newline="\n")
    readers = [read_kdconv, read_crosswoz, read_wikipedia, read_fineweb, read_lccc]
    with Pool(WORKERS) as pool:
        for reader in readers:
            url_of = {}

            def remember(records):
                for batch in chunks(records):
                    for record in batch:
                        if "url" in record:
                            url_of[record["doc_id"]] = record["url"]
                    yield batch

            for results in pool.imap(work, remember(reader()), chunksize=1):
                for source, reason, document in results:
                    stats[source]["read"] += 1
                    if document is None:
                        stats[source][f"dropped: {reason}"] += 1
                        continue
                    key = (document["source"], document["fingerprint"])
                    if key in fingerprints:
                        stats[source]["dropped: exact copy"] += 1
                        continue
                    fingerprints.add(key)
                    style, split = document["style"], document["split"]
                    stats[source][f"kept {style} {split}"] += 1
                    stats[source][f"chars {style} {split}"] += document["chars"]
                    if document["source"] == "fineweb2":
                        urls.write(f"{document['doc_id']}\t{url_of[document['doc_id']]}\t{source}\n")
                    if split in outputs:
                        outputs[split].write(json.dumps(document, ensure_ascii=False) + "\n")
                    else:
                        pools[split].append(document)
            names = ["fineweb2-hq", "fineweb2"] if reader is read_fineweb else [reader.__name__.removeprefix("read_")]
            for name in names:
                print(f"read {name}: {dict(stats[name])}", flush=True)
    for handle in outputs.values():
        handle.close()
    urls.close()

    for split, budgets in (("train", TRAIN_BUDGET), ("heldout", HELDOUT_BUDGET)):
        chosen_chars = collections.Counter()
        documents = sorted(pools[split], key=lambda d: (d["style"], CHAT_PRIORITY.get(d["source"], 0), d["pick"]))
        with open(WORK / f"{split}.candidates.jsonl", "w", encoding="utf-8", newline="\n") as handle:
            for document in documents:
                style = document["style"]
                if chosen_chars[style] >= budgets[style]:
                    continue
                chosen_chars[style] += document["chars"]
                stats["picked"][f"{split} {style} {document['collection']} documents"] += 1
                stats["picked"][f"{split} {style} {document['collection']} chars"] += document["chars"]
                handle.write(json.dumps({key: document[key] for key in ("source", "doc_id", "group_id", "style", "chars", "pick", "text")}, ensure_ascii=False) + "\n")
        print(f"{split}: picked {dict(chosen_chars)}", flush=True)
    (WORK / "prepare-stats.json").write_text(json.dumps(stats, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")


if __name__ == "__main__":
    main()
