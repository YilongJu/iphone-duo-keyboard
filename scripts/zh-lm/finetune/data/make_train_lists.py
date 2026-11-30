"""Writes the candidate lists of the fine-tune training cases, as make_lists.py of the benchmark does.

Reads build/zh-lm/finetune/data/train_cases.jsonl and train_val_cases.jsonl and writes
train_lists.jsonl and train_val_lists.jsonl next to them, with the fields of the benchmark lists:
id, set, category, style ("tatoeba" for the Tatoeba cases), length_bin, context ("" for the
Tatoeba cases), intended, candidates, engine_scores, intended_rank. It also writes
train_lists.summary.json with the counts and oracle shares.

The engine is build/zh-lm/finetune/engine/duo_cli, a copy of build/zh-lm/engine/duo_cli (the
build of the benchmark lists), checked by its MD5. The mode is pinyin-nbest with nbest=8 keep=4,
with Shared/lexicon-pinyin.bin. duo_cli runs on one thread, so the cases are cut into SHARDS parts
and SHARDS duo_cli processes run at the same time. A finished part is kept in
build/zh-lm/finetune/data/nbest-shards/, so a new start skips it.

Usage (WSL, inside cpu_lock.py run with --threads 8):
    python3 scripts/zh-lm/finetune/data/make_train_lists.py
"""
import hashlib
import json
import os
import subprocess
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "scripts" / "typing-evaluation"))
from score import normalize  # noqa: E402

DATA = ROOT / "build" / "zh-lm" / "finetune" / "data"
SHARD_DIR = DATA / "nbest-shards"
CLI = ROOT / "build" / "zh-lm" / "finetune" / "engine" / "duo_cli"
CLI_MD5 = "c5fb80540f1539e987a517cdf5cc8669"  # build/zh-lm/engine/duo_cli of 2026-11-28 12:42
LEXICON = ROOT / "Shared" / "lexicon-pinyin.bin"
LEXICON_MD5 = "04933831a9a0461e4dfeb65a3efc511c"
NBEST, KEEP = 8, 4
SPLITS = {"train": "train_cases.jsonl", "train_val": "train_val_cases.jsonl"}


def md5(path: Path) -> str:
    digest = hashlib.md5()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def read_cases(path: Path) -> list[dict]:
    with open(path, encoding="utf-8") as file:
        return [json.loads(line) for line in file]


def run_shards(name: str, cases: list[dict], shards: int) -> dict[str, list[tuple[str, float]]]:
    for case in cases:
        if "\t" in case["typed"] or "\n" in case["typed"] or "\t" in case["id"]:
            raise SystemExit(f"case {case['id']} holds a tab or a line break")
    parts = [cases[index::shards] for index in range(shards)]
    running = []
    for index, part in enumerate(parts):
        output = SHARD_DIR / f"{name}.{index}.tsv"
        if output.exists():
            print(f"{name} part {index}: kept from an earlier run", flush=True)
            continue
        source = output.with_suffix(".in")
        source.write_text("".join(f"{case['id']}\t{case['typed']}\n" for case in part), encoding="utf-8", newline="\n")
        partial = output.with_suffix(".partial")
        streams = [open(source, "rb"), open(partial, "wb"), open(output.with_suffix(".err"), "wb")]
        process = subprocess.Popen([str(CLI), "pinyin-nbest", str(LEXICON), f"nbest={NBEST}", f"keep={KEEP}"],
                                   stdin=streams[0], stdout=streams[1], stderr=streams[2])
        running.append((index, process, streams, partial, output))
    for index, process, streams, partial, output in running:
        process.wait()
        for stream in streams:
            stream.close()
        if process.returncode != 0:
            error = output.with_suffix(".err").read_text(encoding="utf-8", errors="replace")
            raise SystemExit(f"duo_cli part {index} of {name} ended with code {process.returncode}: {error}")
        os.replace(partial, output)
        print(f"{name} part {index}: done", flush=True)
    readings = {}
    for index, part in enumerate(parts):
        lines = (SHARD_DIR / f"{name}.{index}.tsv").read_text(encoding="utf-8").splitlines()
        if len(lines) != len(part):
            raise SystemExit(f"duo_cli gave {len(lines)} lines for {len(part)} cases in part {index} of {name}")
        for case, line in zip(part, lines):
            fields = line.split("\t")
            if fields[0] != case["id"] or len(fields) % 2 != 1:
                raise SystemExit(f"bad duo_cli line for {case['id']}: {line!r}")
            readings[case["id"]] = [(fields[i], float(fields[i + 1])) for i in range(1, len(fields), 2)]
    return readings


def main():
    shards = int(os.environ["CPU_LOCK_THREADS"])
    if not 1 <= shards <= 8:
        raise SystemExit(f"CPU_LOCK_THREADS is {shards}; it must be 1 to 8")
    for path, expected in ((CLI, CLI_MD5), (LEXICON, LEXICON_MD5)):
        found = md5(path)
        if found != expected:
            raise SystemExit(f"{path} has MD5 {found}, expected {expected}")
    SHARD_DIR.mkdir(parents=True, exist_ok=True)
    summary = {"engine": str(CLI.relative_to(ROOT)), "engine_md5": CLI_MD5, "lexicon": str(LEXICON.relative_to(ROOT)),
               "lexicon_md5": LEXICON_MD5, "nbest": NBEST, "keep": KEEP, "sets": {}}
    for name, file_name in SPLITS.items():
        cases = read_cases(DATA / file_name)
        readings = run_shards(name, cases, shards)
        rows = []
        for case in cases:
            tatoeba = "context" not in case
            texts = [text for text, _ in readings[case["id"]]]
            normal = [normalize("pinyin", text) for text in texts]
            if len(set(normal)) != len(normal):
                raise SystemExit(f"{case['id']}: two readings are equal after normalize()")
            intended = normalize("pinyin", case["intended"])
            rows.append({
                "id": case["id"], "set": name, "category": case["category"],
                "style": "tatoeba" if tatoeba else case["style"], "length_bin": case["length_bin"],
                "context": "" if tatoeba else case["context"], "intended": case["intended"],
                "candidates": texts, "engine_scores": [score for _, score in readings[case["id"]]],
                "intended_rank": normal.index(intended) if intended in normal else -1,
            })
        output = DATA / file_name.replace("_cases", "_lists")
        with open(output, "w", encoding="utf-8", newline="\n") as file:
            for row in rows:
                file.write(json.dumps(row, ensure_ascii=False) + "\n")
        count = len(rows)
        ranks = Counter(row["intended_rank"] for row in rows)
        summary["sets"][name] = {
            "cases": count,
            "cases_without_reading": sum(1 for row in rows if not row["candidates"]),
            "candidates_per_case_mean": sum(len(row["candidates"]) for row in rows) / count,
            "cases_with_8_candidates": sum(1 for row in rows if len(row["candidates"]) == NBEST),
            "engine_first_right": ranks[0], "engine_first_share": ranks[0] / count,
            "oracle_right": count - ranks[-1], "oracle_share": (count - ranks[-1]) / count,
            "intended_rank_histogram": {str(rank): ranks[rank] for rank in sorted(ranks)},
        }
        print(f"wrote {output.name}: {count} cases, engine first {ranks[0] / count:.4f}, "
              f"oracle {(count - ranks[-1]) / count:.4f}", flush=True)
    (DATA / "train_lists.summary.json").write_text(json.dumps(summary, indent=1) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
