"""Builds the streams of the auto language benchmark in cases/dev.jsonl and cases/test.jsonl.

One case is one stream: the exact characters a person types from the start of a sentence, in
lower case letters, apostrophe and space. A detector reads each prefix of the stream and says
how likely the person is typing Pinyin.

Sources:
- English sentences: Tatoeba English export, CC BY 2.0 FR, https://tatoeba.org. The script takes
  the Tatoeba ids that scripts/typing-evaluation/cases/english.{dev,test}.jsonl use, and reads
  each whole sentence from the cached export, cut into words as build_english_cases.py does.
- English AI and software sentences: scripts/typing-evaluation/cases/english-domain-stream.*.jsonl.
- Chinese clauses: scripts/typing-evaluation/cases/pinyin.{dev,test}.jsonl, plus more clauses
  from the cached Tatoeba Mandarin export, made into Pinyin with pypinyin as
  build_pinyin_cases.py does.
- Words for word-by-word commits: the hanzi column of Shared/pinyin-dictionary.txt.
- Slips: scripts/typing-evaluation/keyboard_noise.py.
- English word list for the flag first_segment_is_english_word: the wordfreq package. The list
  holds every English token at Zipf 3.0 or more (once per million words). A token is letters
  with at most one inner apostrophe. The script writes the list to data/english_words.txt.

The dev and test halves stay apart. A Tatoeba sentence with an even id goes to dev and one with
an odd id to test. An extra Chinese clause is used only when every Tatoeba sentence that holds
it has the same id parity. A test stream whose exact text is also a dev stream is dropped, except
in zh_initials, where short repeats such as "ws " are expected.

The --tatoeba-cache folder holds cmn_sentences.tsv.bz2 and eng_sentences.tsv.bz2.
build_pinyin_cases.py and build_english_cases.py download these two files.

Usage, from the worktree root:
    PYTHONUTF8=1 uv run --with pypinyin --with opencc-python-reimplemented --with wordfreq \
        python scripts/auto-language/build_cases.py --tatoeba-cache D:/Github/iphone-duo-keyboard/build/typing-evaluation
"""
import argparse
import bz2
import hashlib
import json
import random
import re
import sys
from collections import Counter, defaultdict
from importlib.metadata import version
from pathlib import Path

from opencc import OpenCC
from wordfreq import top_n_list, zipf_frequency

import benchmark

ROOT = benchmark.HERE.parents[1]
EVALUATION = ROOT / "scripts" / "typing-evaluation"
# The imports below must not write a __pycache__ folder into scripts/typing-evaluation.
sys.dont_write_bytecode = True
sys.path.insert(0, str(EVALUATION))
import keyboard_noise as noise  # noqa: E402
from build_english_cases import tokenize  # noqa: E402
from build_pinyin_cases import CLAUSE, standard_syllables, to_syllables  # noqa: E402

PINYIN_DICTIONARY = ROOT / "Shared" / "pinyin-dictionary.txt"
# The exact Tatoeba exports the typing evaluation cases came from.
CACHE_SHA256 = {
    "cmn_sentences.tsv.bz2": "262a48cacb7693f6e47a2c4c42f216a5c45dd28b9b62014b159628cc908e8fcc",
    "eng_sentences.tsv.bz2": "1a2d75ac07aa5d035bff4e2bf053139dfd3b1f1645f6fd3d76fc852cc9ef6020",
}

SEED = 20261205
# Most IMEs accept "lue" and "nue" for the sound pypinyin writes "lve" and "nve".
EXTRA_SYLLABLES = {"lue", "nue"}
ENGLISH_WORD_MINIMUM_ZIPF = 3.0
ENGLISH_TOKEN = re.compile(r"[a-z]+(?:'[a-z]+)?")

EN_TATOEBA_STREAMS = 3000
EN_TATOEBA_SLIP_STREAMS = 1000
ZH_SLIP_KINDS = ("substitution_adjacent", "deletion", "double_letter", "extra_adjacent", "transposition", "two_errors", "fuzzy_sound")
ZH_SLIP_STREAMS_PER_KIND = 200
# Extra whole clauses, in the length mix of pinyin.*.jsonl: (name, fewest characters, most, count).
ZH_CLAUSE_EXTRA_BINS = [("2-3", 2, 3, 150), ("4-7", 4, 7, 300), ("8-20", 8, 20, 300)]
ZH_WORD_COMMIT_BINS = [("3-7", 3, 7, 500), ("8-20", 8, 20, 500)]
ZH_INITIALS_BIN = ("2-4", 2, 4, 600)

CATEGORY_ORDER = ["en_tatoeba", "en_tatoeba_slip", "en_domain", "zh_clause", "zh_clause_slip", "zh_word_commit", "zh_initials"]
# Categories where the same short stream can come from different sentences.
REPEATS_ALLOWED = {"zh_initials"}


def check_cache(folder: Path) -> dict[str, Path]:
    paths = {}
    for name, expected in CACHE_SHA256.items():
        path = folder / name
        if not path.exists():
            raise SystemExit(f"{path} is missing. Run build_pinyin_cases.py and build_english_cases.py once to download it.")
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        if digest != expected:
            raise SystemExit(f"{path} has SHA-256 {digest}, expected {expected}: a different Tatoeba export")
        paths[name] = path
    return paths


def read_jsonl(path: Path) -> list[dict]:
    with path.open(encoding="utf-8") as lines:
        return [json.loads(line) for line in lines]


def write_syllables() -> frozenset[str]:
    syllables = sorted(standard_syllables() | EXTRA_SYLLABLES)
    header = (f"# Toneless Pinyin syllables: every reading pypinyin {version('pypinyin')} lists for a GB2312 character,\n"
              "# without n, ng, m, hm, hng, plus lue and nue. One syllable per line.\n")
    benchmark.DATA_DIR.mkdir(exist_ok=True)
    benchmark.SYLLABLES_FILE.write_text(header + "\n".join(syllables) + "\n", encoding="utf-8", newline="\n")
    benchmark.pinyin_syllables.cache_clear()
    benchmark.pinyin_syllable_prefixes.cache_clear()
    return benchmark.pinyin_syllables()


def write_english_words() -> frozenset[str]:
    words = []
    for word in top_n_list("en", 200000):
        if zipf_frequency(word, "en") < ENGLISH_WORD_MINIMUM_ZIPF:
            break
        if ENGLISH_TOKEN.fullmatch(word):
            words.append(word)
    header = (f"# English words: every wordfreq {version('wordfreq')} English token at Zipf {ENGLISH_WORD_MINIMUM_ZIPF} or more,\n"
              "# made of lower case letters with at most one inner apostrophe. Most frequent first.\n")
    benchmark.ENGLISH_WORDS_FILE.write_text(header + "\n".join(words) + "\n", encoding="utf-8", newline="\n")
    benchmark.english_words.cache_clear()
    return benchmark.english_words()


def cap(stream: str) -> tuple[str, str]:
    """Cuts a stream to 40 characters, at a word end when one exists, keeping the space typed
    after that word. Returns the stream and how it was cut: none, word_end or inside_word."""
    if len(stream) <= benchmark.STREAM_MAX_LENGTH:
        return stream, "none"
    space = stream.rfind(" ", 0, benchmark.STREAM_MAX_LENGTH)
    if space > 0:
        return stream[:space + 1], "word_end"
    return stream[:benchmark.STREAM_MAX_LENGTH], "inside_word"


# ---- English ----

def load_english_sentences(path: Path, wanted_ids: set[int]) -> dict[int, list[str]]:
    sentences = {}
    with bz2.open(path, "rt", encoding="utf-8") as lines:
        for line in lines:
            sentence_id, _, text = line.rstrip("\n").split("\t", 2)
            number = int(sentence_id)
            if number in wanted_ids:
                words = tokenize(text)
                if words is None:
                    raise SystemExit(f"tatoeba:{number} no longer splits into plain words: {text!r}")
                sentences[number] = words
    missing = wanted_ids - set(sentences)
    if missing:
        raise SystemExit(f"{len(missing)} Tatoeba English ids are missing from {path}, e.g. {sorted(missing)[:5]}")
    return sentences


def english_tatoeba(half: str, sentences: dict[int, list[str]], cases: list[dict], domain_ids: set[int]) -> tuple[list[dict], list[dict]]:
    # Every case's context is the start of its sentence, so a mismatch means the export changed.
    for case in cases:
        number = int(case["source"].split(":")[1])
        context = case["context"].split()
        if sentences[number][:len(context)] != context:
            raise SystemExit(f"{case['id']}: context {case['context']!r} does not start tatoeba:{number}")
    ids = sorted({int(case["source"].split(":")[1]) for case in cases} - domain_ids)
    rng = random.Random(f"{SEED}-{half}-en_tatoeba")
    rng.shuffle(ids)
    needed = EN_TATOEBA_STREAMS + EN_TATOEBA_SLIP_STREAMS
    if len(ids) < needed:
        raise SystemExit(f"{half}: only {len(ids)} Tatoeba English sentences, wanted {needed}")

    clean = []
    for number in ids[:EN_TATOEBA_STREAMS]:
        words = sentences[number]
        clean.append({"category": "en_tatoeba", "language": "en", "raw": " ".join(words) + " ",
                      "intended": " ".join(words), "source": f"tatoeba:{number}", "detail": ""})

    slipped = []
    slip_rng = random.Random(f"{SEED}-{half}-en_tatoeba_slip")
    operators = sorted(noise.LETTER_OPERATORS)
    for number in ids[EN_TATOEBA_STREAMS:needed]:
        words = sentences[number]
        order = operators[:]
        slip_rng.shuffle(order)
        for name in order:
            typed = noise.LETTER_OPERATORS[name](words[0], slip_rng)
            if typed is not None and typed != words[0]:
                break
        else:
            raise SystemExit(f"tatoeba:{number}: no slip changes the first word {words[0]!r}")
        slipped.append({"category": "en_tatoeba_slip", "language": "en", "raw": " ".join([typed] + words[1:]) + " ",
                        "intended": " ".join(words), "source": f"tatoeba:{number}", "detail": name})
    return clean, slipped


def plain_english(text: str) -> str:
    """Lower case; keeps letters, inner apostrophes and single spaces."""
    text = text.lower().replace("\u2019", "'")
    text = re.sub(r"[^a-z' ]", "", text)
    words = [word.strip("'") for word in text.split()]
    return " ".join(word for word in words if word)


def english_domain(rows: list[dict]) -> list[dict]:
    streams = []
    for row in rows:
        text = plain_english(row["intended"])
        if not text:
            continue
        streams.append({"category": "en_domain", "language": "en", "raw": text + " ", "intended": text,
                        "source": row["source"], "detail": row["stream"]})
    return streams


# ---- Chinese ----

def load_chinese_pool(path: Path, valid: set[str], excluded: set[str]) -> dict[str, list[dict]]:
    """Clauses of 2 to 20 characters whose sentences all share one id parity, with their Pinyin."""
    parities = defaultdict(set)
    first_source = {}
    with bz2.open(path, "rt", encoding="utf-8") as lines:
        for line in lines:
            sentence_id, _, text = line.rstrip("\n").split("\t", 2)
            half = "dev" if int(sentence_id) % 2 == 0 else "test"
            for clause in CLAUSE.findall(text):
                if 2 <= len(clause) <= 20:
                    parities[clause].add(half)
                    first_source.setdefault(clause, f"tatoeba:{sentence_id}")
    to_simplified = OpenCC("t2s")
    pools = {"dev": [], "test": []}
    for clause, halves in parities.items():
        if len(halves) != 1 or clause in excluded:
            continue
        if to_simplified.convert(clause) != clause:
            continue
        syllables = to_syllables(clause, valid)
        if syllables is None:
            continue
        pools[next(iter(halves))].append({"text": clause, "syllables": syllables, "source": first_source[clause]})
    return pools


def load_dictionary_words() -> tuple[set[str], int]:
    words = set()
    for line in PINYIN_DICTIONARY.read_text(encoding="utf-8").splitlines():
        fields = line.split("\t")
        if len(fields) != 3:
            raise SystemExit(f"{PINYIN_DICTIONARY}: bad line {line!r}")
        words.add(fields[1])
    return words, max(len(word) for word in words)


def forward_maximum_match(clause: str, words: set[str], longest: int) -> list[tuple[int, int]]:
    """Spans of the words of a clause, by forward maximum matching; an unknown character is a word."""
    spans = []
    start = 0
    while start < len(clause):
        end = start + 1
        for length in range(min(longest, len(clause) - start), 1, -1):
            if clause[start:start + length] in words:
                end = start + length
                break
        spans.append((start, end))
        start = end
    return spans


def draw(pool: list[dict], used: set[str], shortest: int, longest: int, count: int, rng: random.Random, accept, label: str) -> list[dict]:
    candidates = [clause for clause in pool if shortest <= len(clause["text"]) <= longest and clause["text"] not in used]
    candidates.sort(key=lambda clause: clause["text"])
    rng.shuffle(candidates)
    picked = []
    for clause in candidates:
        if accept(clause):
            picked.append(clause)
            used.add(clause["text"])
            if len(picked) == count:
                return picked
    raise SystemExit(f"{label}: only {len(picked)} clauses of {shortest} to {longest} characters, wanted {count}")


def chinese_streams(half: str, base_cases: list[dict], pool: list[dict], dictionary: tuple[set[str], int]) -> list[dict]:
    streams = []
    clean = [case for case in base_cases if case["category"] == "clean"]
    for case in clean:
        streams.append({"category": "zh_clause", "language": "zh", "raw": case["typed"] + " ", "intended": case["intended"],
                        "source": case["source"], "detail": f"pinyin.jsonl {case['length_bin']}"})

    rng = random.Random(f"{SEED}-{half}-zh_clause_slip")
    for kind in ZH_SLIP_KINDS:
        group = [case for case in base_cases if case["category"] == kind]
        if len(group) < ZH_SLIP_STREAMS_PER_KIND:
            raise SystemExit(f"{half}/{kind}: only {len(group)} slip cases, wanted {ZH_SLIP_STREAMS_PER_KIND}")
        for case in sorted(rng.sample(group, ZH_SLIP_STREAMS_PER_KIND), key=lambda case: case["id"]):
            streams.append({"category": "zh_clause_slip", "language": "zh", "raw": case["typed"] + " ", "intended": case["intended"],
                            "source": case["source"], "detail": kind})

    used = {case["intended"] for case in base_cases}
    rng = random.Random(f"{SEED}-{half}-zh_extra")
    for name, shortest, longest, count in ZH_CLAUSE_EXTRA_BINS:
        for clause in draw(pool, used, shortest, longest, count, rng, lambda clause: True, f"{half}/zh_clause {name}"):
            streams.append({"category": "zh_clause", "language": "zh", "raw": "".join(clause["syllables"]) + " ",
                            "intended": clause["text"], "source": clause["source"], "detail": f"extra {name}"})

    words, longest_word = dictionary
    for name, shortest, longest, count in ZH_WORD_COMMIT_BINS:
        def several_words(clause):
            return len(forward_maximum_match(clause["text"], words, longest_word)) >= 2
        for clause in draw(pool, used, shortest, longest, count, rng, several_words, f"{half}/zh_word_commit {name}"):
            spans = forward_maximum_match(clause["text"], words, longest_word)
            typed = " ".join("".join(clause["syllables"][start:end]) for start, end in spans)
            segmented = " ".join(clause["text"][start:end] for start, end in spans)
            streams.append({"category": "zh_word_commit", "language": "zh", "raw": typed + " ", "intended": segmented,
                            "source": clause["source"], "detail": name})

    name, shortest, longest, count = ZH_INITIALS_BIN
    for clause in draw(pool, used, shortest, longest, count, rng, lambda clause: True, f"{half}/zh_initials"):
        initials = "".join(syllable[0] for syllable in clause["syllables"])
        streams.append({"category": "zh_initials", "language": "zh", "raw": initials + " ", "intended": clause["text"],
                        "source": clause["source"], "detail": name})
    return streams


# ---- Assembly ----

def finish(half: str, raw_streams: list[dict], english: frozenset[str], dev_streams: set[str] | None) -> tuple[list[dict], Counter]:
    dropped = Counter()
    seen = set()
    numbers = Counter()
    cases = []
    by_category = defaultdict(list)
    for stream in raw_streams:
        by_category[stream["category"]].append(stream)
    if set(by_category) != set(CATEGORY_ORDER):
        raise SystemExit(f"{half}: categories {sorted(by_category)} differ from {CATEGORY_ORDER}")
    for category in CATEGORY_ORDER:
        for stream in by_category[category]:
            text, cut = cap(stream["raw"])
            if set(text) - benchmark.STREAM_CHARACTERS or text.startswith(" ") or "  " in text:
                raise SystemExit(f"{half}/{category}: bad stream {text!r}")
            if category not in REPEATS_ALLOWED:
                if (stream["language"], text) in seen:
                    dropped[f"{category} repeat in {half}"] += 1
                    continue
                if dev_streams is not None and text in dev_streams:
                    dropped[f"{category} also in dev"] += 1
                    continue
            seen.add((stream["language"], text))
            segment = benchmark.first_segment(text)
            open_end = cut == "inside_word" and " " not in text
            number = numbers[category]
            numbers[category] += 1
            cases.append({
                "id": f"al-{half}-{category}-{number:05d}", "split": half, "language": stream["language"],
                "category": category, "stream": text, "first_segment": segment, "source": stream["source"],
                "first_segment_parses_as_pinyin": benchmark.parses_as_pinyin(segment, open_end=open_end),
                "first_segment_is_english_word": segment in english,
                "cut": cut, "detail": stream["detail"], "intended": stream["intended"],
            })
    texts = defaultdict(set)
    for case in cases:
        texts[case["stream"]].add(case["language"])
    both = [text for text, languages in texts.items() if len(languages) > 1]
    if both:
        raise SystemExit(f"{half}: {len(both)} streams appear as both English and Chinese, e.g. {both[:5]}")
    return cases, dropped


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--tatoeba-cache", required=True, type=Path,
                        help="folder that holds cmn_sentences.tsv.bz2 and eng_sentences.tsv.bz2")
    arguments = parser.parse_args()
    caches = check_cache(arguments.tatoeba_cache)

    write_syllables()
    english = write_english_words()
    print(f"wrote {benchmark.SYLLABLES_FILE.relative_to(ROOT)}: {len(benchmark.pinyin_syllables())} syllables")
    print(f"wrote {benchmark.ENGLISH_WORDS_FILE.relative_to(ROOT)}: {len(english)} words")

    english_cases = {half: read_jsonl(EVALUATION / "cases" / f"english.{half}.jsonl") for half in benchmark.SPLITS}
    domain_rows = {half: read_jsonl(EVALUATION / "cases" / f"english-domain-stream.{half}.jsonl") for half in benchmark.SPLITS}
    pinyin_cases = {half: read_jsonl(EVALUATION / "cases" / f"pinyin.{half}.jsonl") for half in benchmark.SPLITS}

    wanted = {int(case["source"].split(":")[1]) for half in benchmark.SPLITS for case in english_cases[half]}
    sentences = load_english_sentences(caches["eng_sentences.tsv.bz2"], wanted)

    base_clauses = {case["intended"] for half in benchmark.SPLITS for case in pinyin_cases[half]}
    pools = load_chinese_pool(caches["cmn_sentences.tsv.bz2"], standard_syllables(), base_clauses)
    dictionary = load_dictionary_words()
    print(f"extra Chinese clause pool: dev {len(pools['dev'])}, test {len(pools['test'])}")

    benchmark.CASES_DIR.mkdir(exist_ok=True)
    dev_texts = None
    for half in benchmark.SPLITS:
        domain_ids = {int(row["source"].split(":")[1]) for row in domain_rows[half] if row["source"].startswith("tatoeba:")}
        clean, slipped = english_tatoeba(half, sentences, english_cases[half], domain_ids)
        raw = clean + slipped + english_domain(domain_rows[half])
        raw += chinese_streams(half, pinyin_cases[half], pools[half], dictionary)
        cases, dropped = finish(half, raw, english, dev_texts)
        if half == "dev":
            dev_texts = {case["stream"] for case in cases}
        path = benchmark.CASES_DIR / f"{half}.jsonl"
        path.write_text("".join(json.dumps(case, ensure_ascii=False) + "\n" for case in cases), encoding="utf-8", newline="\n")
        counts = Counter((case["language"], case["category"]) for case in cases)
        print(f"wrote {path.relative_to(ROOT)}: {len(cases)} streams")
        for (language, category), count in sorted(counts.items(), key=lambda item: CATEGORY_ORDER.index(item[0][1])):
            group = [case for case in cases if case["category"] == category]
            parses = sum(case["first_segment_parses_as_pinyin"] for case in group)
            words = sum(case["first_segment_is_english_word"] for case in group)
            cuts = Counter(case["cut"] for case in group)
            print(f"  {category:16s} {count:5d}   first segment parses as Pinyin {parses:5d}   is an English word {words:5d}"
                  f"   cut {dict(cuts)}   e.g. {group[0]['stream']!r}")
        for reason, count in sorted(dropped.items()):
            print(f"  dropped {count} streams: {reason}")


if __name__ == "__main__":
    main()
