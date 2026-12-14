"""Builds the per-person text streams of the personal word count benchmark.

The design is docs/personal-word-counts-design.md, section "Benchmark". For each corpus the script
cleans every post (clean_text.py), picks persons with enough text, keeps each person's posts in
time order, cuts them to about TARGET at a whole post, and writes one JSONL per person:

    build/personal-words/streams/<corpus>/<dev|test>/<person>.jsonl
    build/personal-words/streams/manifest.json     (counts and time span per person)
    scripts/personal-words/data/stats.json         (counts only, persons numbered, no ids)

<person> is the first 16 hex digits of SHA-256 of "personal-words:<corpus>:<user name>".

Selection (seeded, so a rerun picks the same persons):
- A person qualifies with at least MINIMUM Chinese characters (Zhihu, V2EX) or words (Hacker News,
  Blogs) in the cleaned text of the whole source file.
- V2EX: only qualifying persons whose English words per 100 Chinese characters are at least the
  median of all qualifying persons stay in the pool.
- The pool, sorted by user name, is shuffled with random.Random(f"{SEED}-{corpus}-select"); the
  first PERSONS go to dev and the next PERSONS to test.

Cut: posts in time order (ties by post id) are added until the total reaches TARGET. A post that
would take the total past 1.25 * TARGET is left out, and the cut ends there, when the total is
already at least 0.8 * TARGET.

Chinese units (Zhihu, V2EX), in the order of the text:
- {"kind": "zh", "text", "words", "letters", "syllables"}: a run of Chinese characters, cut into
  dictionary words by the frequency cut of scripts/zh-lm/predict/simulate.py Dictionary.segment
  (Shared/pinyin-dictionary.txt) and packed into chunks of at most CHUNK characters at word
  boundaries. The Pinyin comes from to_syllables() of
  scripts/typing-evaluation/build_pinyin_cases.py. When to_syllables() refuses the chunk, the unit
  keeps its text with "skip": true and no letters.
- {"kind": "en", "text"}: a Latin word inside the Chinese text.
- {"kind": "mark", "text"}: one punctuation mark or symbol, a run of digits, or "\\n" for a line
  break.
Every unit keeps "post" and "time", and "space_before": true when a space came before it. The
unit texts, with a space where "space_before" is set, give back the cleaned post exactly.

English units (Hacker News, Blogs): one {"kind": "sentence"} per sentence, with the clean sentence
("text"), its words ("words"), the same words typed with slips ("typed", one entry per word) and
the slips made ("slips": [word index, operator name]). A word gets a slip with probability
1 - (1 - SLIP_RATE) ** (its lower-case letters); the operator is drawn from
keyboard_noise.LETTER_OPERATORS. The seed is random.Random(f"{SEED}-{corpus}-{person}-slips").

Usage, from the repository root (after fetch_sources.py):
    uv run --no-project --with zstandard --with pyarrow --with pypinyin --with opencc-python-reimplemented \
        python -I -X utf8 scripts/personal-words/data/build_streams.py zhihu v2ex hn blogs
"""
import argparse
import datetime
import hashlib
import io
import json
import random
import re
import shutil
import statistics
import sys
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "scripts" / "typing-evaluation"))
sys.path.insert(0, str(ROOT / "scripts" / "zh-lm" / "predict"))
import clean_text as clean  # noqa: E402

RAW = ROOT / "build" / "personal-words" / "raw"
OUT = ROOT / "build" / "personal-words" / "streams"
STATS = HERE / "stats.json"
SOURCES = json.loads((HERE / "sources.json").read_text(encoding="utf-8"))

SEED = "personal-words-20261212"
PLAN = {
    "zhihu": {"language": "zh", "persons": 16, "minimum": 20000, "target": 20000},
    "v2ex": {"language": "zh", "persons": 16, "minimum": 20000, "target": 20000},
    "hn": {"language": "en", "persons": 12, "minimum": 20000, "target": 5000},
    "blogs": {"language": "en", "persons": 12, "minimum": 20000, "target": 5000},
}
OVER = 1.25
UNDER = 0.8
CHUNK = 12
# Chance of a slip per typed letter: SLIP_RATE of scripts/auto-language/detectors/lexicon_bayes.py.
# build_english_cases.py and build_external_english_cases.py set no rate for whole text (one slip
# per case), so this is the only per-letter rate in the repository.
SLIP_RATE = 0.01

HAN_RUN = re.compile("[" + clean.HAN + "]+")
LATIN_WORD = re.compile(r"[A-Za-z]+(?:'[A-Za-z]+)*")
# A Latin word inside Chinese text may hold digits after its first letter, as "IPv6" or "V2EX".
LATIN_TOKEN = re.compile(r"[A-Za-z][A-Za-z0-9]*(?:'[A-Za-z]+)*")
TOKEN = re.compile(
    "(?P<han>[" + clean.HAN + "]+)|(?P<latin>" + LATIN_TOKEN.pattern + ")|(?P<digit>[0-9]+(?:[.,:][0-9]+)*)"
    r"|(?P<newline>\n)|(?P<space> )|(?P<other>.)", re.S)
MONTHS = {name: number for number, name in enumerate(
    ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december"], 1)}


def person_id(corpus: str, name: str) -> str:
    return hashlib.sha256(f"personal-words:{corpus}:{name}".encode("utf-8")).hexdigest()[:16]


def iso(seconds: int) -> str:
    return datetime.datetime.fromtimestamp(seconds, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---- Readers: each yields (user name, post id, sort time, time label, raw text) ----

def read_zhihu():
    import zstandard
    with (RAW / SOURCES["zhihu"]["file"]).open("rb") as handle:
        lines = io.TextIOWrapper(zstandard.ZstdDecompressor().stream_reader(handle), encoding="utf-8")
        seen = set()
        for line in lines:
            row = json.loads(line)
            if not row["author_token"] or not row["content"] or row["id"] in seen:
                continue
            seen.add(row["id"])
            if row["created_time"] is None:
                raise SystemExit(f"zhihu answer {row['id']} has no created_time")
            yield row["author_token"], str(row["id"]), int(row["created_time"]), iso(int(row["created_time"])), row["content"]


def read_v2ex():
    import pyarrow.parquet as pq
    table = pq.read_table(RAW / SOURCES["v2ex"]["file"], columns=["id", "commenter", "content", "create_at"]).to_pydict()
    for post, name, content, time in zip(table["id"], table["commenter"], table["content"], table["create_at"]):
        if not name or not content:
            continue
        if time is None or time <= 0:
            raise SystemExit(f"v2ex comment {post} has no create_at")
        yield name, str(post), int(time), iso(int(time)), content


def read_hn():
    import pyarrow.parquet as pq
    columns = ["id", "type", "by", "time", "text", "deleted", "dead"]
    for batch in pq.ParquetFile(RAW / SOURCES["hn"]["file"]).iter_batches(columns=columns, batch_size=100000):
        table = batch.to_pydict()
        for post, kind, name, time, text, deleted, dead in zip(*(table[column] for column in columns)):
            if kind != "comment" or not name or not text or deleted or dead:
                continue
            seconds = int(time.replace(tzinfo=datetime.timezone.utc).timestamp())
            yield name, str(post), seconds, iso(seconds), text


BLOG_POST = re.compile(r"<date>(.*?)</date>\s*<post>(.*?)</post>", re.S)


def blog_date(text: str) -> datetime.date | None:
    parts = text.strip().split(",")
    if len(parts) != 3 or parts[1].strip().lower() not in MONTHS:
        return None
    try:
        return datetime.date(int(parts[2]), MONTHS[parts[1].strip().lower()], int(parts[0]))
    except ValueError:
        return None


def read_blogs():
    """A blogger with a date that is not an English day,month,year date is left out as a whole,
    because the posts could not be put in time order. Within one day the file order stays."""
    with zipfile.ZipFile(RAW / SOURCES["blogs"]["file"]) as archive:
        for member in sorted(archive.namelist()):
            if not member.endswith(".xml"):
                continue
            name = Path(member).name.split(".")[0]
            posts = BLOG_POST.findall(archive.read(member).decode("latin-1"))
            dates = [blog_date(date) for date, _ in posts]
            if not posts or any(date is None for date in dates):
                read_blogs.unparsed += 1
                continue
            for index, ((_, text), date) in enumerate(zip(posts, dates)):
                yield name, f"{name}-{index:05d}", date.toordinal() * 100000 + index, date.isoformat(), text


read_blogs.unparsed = 0
READERS = {"zhihu": read_zhihu, "v2ex": read_v2ex, "hn": read_hn, "blogs": read_blogs}
CLEANERS = {"zhihu": clean.clean_zhihu, "v2ex": clean.clean_v2ex, "hn": clean.clean_hn, "blogs": clean.clean_blog}


def han_count(text: str) -> int:
    return sum(len(run) for run in HAN_RUN.findall(text))


# ---- Selection ----

def select(corpus: str) -> tuple[dict, dict]:
    plan, cleaner = PLAN[corpus], CLEANERS[corpus]
    measure, english, posts, reposts = {}, {}, {}, 0
    for name, _, _, _, raw in READERS[corpus]():
        text = cleaner(raw)
        if text is None:
            reposts += 1
            continue
        words = len((LATIN_TOKEN if plan["language"] == "zh" else LATIN_WORD).findall(text))
        measure[name] = measure.get(name, 0) + (han_count(text) if plan["language"] == "zh" else words)
        english[name] = english.get(name, 0) + words
        posts[name] = posts.get(name, 0) + 1
    qualifying = sorted(name for name, value in measure.items() if value >= plan["minimum"])
    info = {"persons_in_file": len(measure), "posts_in_file": sum(posts.values()), "reposts_dropped": reposts,
            "qualifying_persons": len(qualifying)}
    if corpus == "blogs":
        info["bloggers_left_out_for_unparsed_dates"] = read_blogs.unparsed
    pool = qualifying
    if corpus == "v2ex":
        share = {name: 100 * english[name] / measure[name] for name in qualifying}
        median = statistics.median(share.values())
        pool = [name for name in qualifying if share[name] >= median]
        info["median_english_words_per_100_chinese_characters"] = round(median, 3)
        info["pool_at_or_above_median"] = len(pool)
    if len(pool) < 2 * plan["persons"]:
        raise SystemExit(f"{corpus}: {len(pool)} persons in the pool, wanted {2 * plan['persons']}")
    rng = random.Random(f"{SEED}-{corpus}-select")
    order = pool[:]
    rng.shuffle(order)
    chosen = {name: "dev" for name in order[:plan["persons"]]}
    chosen.update({name: "test" for name in order[plan["persons"]:2 * plan["persons"]]})
    return chosen, info


def collect(corpus: str, chosen: dict) -> dict:
    cleaner, by_person = CLEANERS[corpus], {name: [] for name in chosen}
    for name, post, sort_time, label, raw in READERS[corpus]():
        if name in chosen:
            text = cleaner(raw)
            if text:
                by_person[name].append((sort_time, post, label, text))
    for name in by_person:
        by_person[name].sort(key=lambda item: (item[0], item[1]))
    return by_person


def cut(posts: list, language: str, target: int) -> list:
    kept, total = [], 0
    for item in posts:
        if total >= target:
            break
        size = han_count(item[3]) if language == "zh" else len(LATIN_WORD.findall(item[3]))
        if total + size > OVER * target and total >= UNDER * target:
            break
        kept.append(item)
        total += size
    return kept


# ---- Chinese units ----

class ChineseUnits:
    def __init__(self):
        from opencc import OpenCC
        import build_pinyin_cases
        import simulate
        self.dictionary = simulate.Dictionary()
        self.valid = build_pinyin_cases.standard_syllables()
        self.to_syllables = build_pinyin_cases.to_syllables
        self.to_simplified = OpenCC("t2s")
        self.traditional_cache = {}

    def chunks(self, run: str) -> list[list[str]]:
        groups, current, length = [], [], 0
        for word in self.dictionary.segment(run):
            if current and length + len(word) > CHUNK:
                groups.append(current)
                current, length = [], 0
            current.append(word)
            length += len(word)
        if current:
            groups.append(current)
        return groups

    def traditional(self, character: str) -> bool:
        if character not in self.traditional_cache:
            self.traditional_cache[character] = self.to_simplified.convert(character) != character
        return self.traditional_cache[character]

    def post_units(self, post: str, label: str, text: str) -> list[dict]:
        units, space = [], False
        for match in TOKEN.finditer(text):
            kind = match.lastgroup
            piece = match.group()
            if kind == "space":
                space = True
                continue
            pieces = []
            if kind == "han":
                for words in self.chunks(piece):
                    chunk = "".join(words)
                    unit = {"kind": "zh", "text": chunk, "words": words}
                    syllables = self.to_syllables(chunk, self.valid)
                    if syllables is None:
                        unit["skip"] = True
                    else:
                        unit["letters"] = "".join(syllables)
                        unit["syllables"] = syllables
                    pieces.append(unit)
            elif kind == "latin":
                pieces.append({"kind": "en", "text": piece})
            else:
                pieces.append({"kind": "mark", "text": piece})
            for index, unit in enumerate(pieces):
                unit["post"], unit["time"] = post, label
                if space and index == 0:
                    unit["space_before"] = True
                units.append(unit)
            space = False
        rebuilt = "".join((" " if unit.get("space_before") else "") + unit["text"] for unit in units)
        if rebuilt != text:
            raise SystemExit(f"post {post}: the units do not give back the cleaned text")
        return units

    def counts(self, units: list[dict]) -> dict:
        zh = [unit for unit in units if unit["kind"] == "zh"]
        en = [unit for unit in units if unit["kind"] == "en"]
        characters = sum(len(unit["text"]) for unit in zh)
        words = sum(len(unit["words"]) for unit in zh)
        traditional = sum(1 for unit in zh for character in unit["text"] if self.traditional(character))
        return {
            "units": len(units), "zh_units": len(zh), "zh_units_skipped": sum(1 for unit in zh if unit.get("skip")),
            "en_units": len(en), "mark_units": len(units) - len(zh) - len(en),
            "chinese_characters": characters,
            "chinese_characters_skipped": sum(len(unit["text"]) for unit in zh if unit.get("skip")),
            "chinese_dictionary_words": words,
            "english_share": round(len(en) / (len(en) + words), 4) if en or words else 0.0,
            "english_words_per_100_chinese_characters": round(100 * len(en) / characters, 3) if characters else 0.0,
            "traditional_character_share": round(traditional / characters, 4) if characters else 0.0,
        }


# ---- English units ----

ABBREVIATIONS = {"mr", "mrs", "ms", "dr", "prof", "sr", "jr", "st", "vs", "etc", "e.g", "i.e", "u.s", "u.k", "no", "fig",
                 "inc", "ltd", "co", "corp", "approx", "dept", "est", "min", "max", "mt", "ave", "ca", "cf", "al"}
SENTENCE_END = re.compile(r"[.!?]+[\"')\]]*(?:\s+|$)")


def sentences(paragraph: str) -> list[str]:
    found, start = [], 0
    for match in SENTENCE_END.finditer(paragraph):
        before = paragraph[start:match.start()].split()
        token = before[-1].lower().lstrip("\"'([") if before else ""
        rest = paragraph[match.end():match.end() + 1]
        if match.end() < len(paragraph) and (token in ABBREVIATIONS or (len(token) == 1 and token.isalpha()) or rest.islower()):
            continue
        piece = paragraph[start:match.end()].strip()
        if piece:
            found.append(piece)
        start = match.end()
    tail = paragraph[start:].strip()
    if tail:
        found.append(tail)
    return found


def slip_word(word: str, rng: random.Random, noise) -> tuple[str, str | None]:
    letters = sum(1 for character in word if character in noise.KEY_POSITION)
    if letters == 0 or rng.random() >= 1 - (1 - SLIP_RATE) ** letters:
        return word, None
    names = sorted(noise.LETTER_OPERATORS)
    rng.shuffle(names)
    for name in names:
        typed = noise.LETTER_OPERATORS[name](word, rng)
        if typed is not None and typed != word:
            return typed, name
    return word, None


def english_units(post: str, label: str, text: str, rng: random.Random, noise) -> list[dict]:
    units = []
    for paragraph in text.split("\n"):
        for sentence in sentences(paragraph):
            words = LATIN_WORD.findall(sentence)
            typed, slips = [], []
            for index, word in enumerate(words):
                result, name = slip_word(word, rng, noise)
                typed.append(result)
                if name is not None:
                    slips.append([index, name])
            units.append({"kind": "sentence", "text": sentence, "words": words, "typed": typed, "slips": slips,
                          "post": post, "time": label})
    return units


def english_counts(units: list[dict]) -> dict:
    words = sum(len(unit["words"]) for unit in units)
    slipped = sum(len(unit["slips"]) for unit in units)
    return {"units": len(units), "sentences": len(units), "words": words, "slipped_words": slipped,
            "slipped_word_share": round(slipped / words, 4) if words else 0.0}


# ---- Main ----

def build(corpus: str, chinese: ChineseUnits | None, noise) -> tuple[dict, dict]:
    plan = PLAN[corpus]
    chosen, info = select(corpus)
    print(f"{corpus}: {info}", flush=True)
    by_person = collect(corpus, chosen)
    target_dir = OUT / corpus
    if target_dir.exists():
        shutil.rmtree(target_dir)
    persons = []
    for name in sorted(chosen, key=lambda name: (chosen[name], person_id(corpus, name))):
        split, pid = chosen[name], person_id(corpus, name)
        posts = cut(by_person[name], plan["language"], plan["target"])
        units = []
        if plan["language"] == "zh":
            for _, post, label, text in posts:
                units.extend(chinese.post_units(post, label, text))
            counts = chinese.counts(units)
        else:
            rng = random.Random(f"{SEED}-{corpus}-{pid}-slips")
            for _, post, label, text in posts:
                units.extend(english_units(post, label, text, rng, noise))
            counts = english_counts(units)
        first, last = posts[0], posts[-1]
        span = (last[0] - first[0]) / 86400 if corpus != "blogs" else (last[0] // 100000 - first[0] // 100000)
        record = {"corpus": corpus, "split": split, "person": pid, "posts": len(posts), **counts,
                  "first_time": first[2], "last_time": last[2], "span_days": round(span, 1)}
        path = target_dir / split / f"{pid}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("".join(json.dumps(unit, ensure_ascii=False) + "\n" for unit in units), encoding="utf-8", newline="\n")
        persons.append(record)
        print(f"  {split} {pid}: {record['posts']} posts, {record['units']} units", flush=True)
    return {"plan": plan, "selection": info, "persons": persons}, info


def stats_of(entry: dict) -> dict:
    """The committed summary: counts only, persons numbered in each split."""
    out = {"plan": entry["plan"], "selection": entry["selection"], "splits": {}}
    for split in ("dev", "test"):
        rows = [person for person in entry["persons"] if person["split"] == split]
        numbered = []
        for number, person in enumerate(rows, 1):
            row = {key: value for key, value in person.items() if key not in ("corpus", "split", "person", "first_time", "last_time")}
            numbered.append({"number": number, **row})
        totals = {key: sum(row[key] for row in rows) for key in rows[0]
                  if isinstance(rows[0][key], int) and key not in ("number", "span_days")}
        out["splits"][split] = {"persons": len(rows), "totals": totals, "per_person": numbered}
    return out


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("corpora", nargs="+", choices=sorted(PLAN))
    arguments = parser.parse_args()
    import keyboard_noise as noise
    chinese = ChineseUnits() if any(PLAN[corpus]["language"] == "zh" for corpus in arguments.corpora) else None
    manifest_path = OUT / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else {}
    stats = json.loads(STATS.read_text(encoding="utf-8")) if STATS.exists() else {}
    for corpus in arguments.corpora:
        entry, _ = build(corpus, chinese, noise)
        manifest[corpus] = entry
        stats[corpus] = stats_of(entry)
        OUT.mkdir(parents=True, exist_ok=True)
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
        STATS.write_text(json.dumps(stats, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    main()
