"""Downloads the source text for the Chinese language-model data into build/zh-lm/data/raw/.

Each source goes into its own folder. The script uses no account token, and it skips a file that
is already there.

Sources (see the report of this job for the licences):
- lccc: LCCC-base, Weibo dialogues, from the Hub mirror silver/lccc (MIT).
- kdconv: KdConv, crowd-written dialogues on films, music and travel, thu-coai/kdconv (Apache-2.0).
- crosswoz: CrossWOZ, crowd-written dialogues on trips in Beijing, GEM/CrossWOZ (Apache-2.0).
- wikipedia: Chinese Wikipedia of 2023-11-01, one of six files, wikimedia/wikipedia (CC BY-SA 4.0).
- fineweb2: FineWeb-2 Mandarin web pages, HuggingFaceFW/fineweb-2 (ODC-BY 1.0): the whole test
  file, plus FINEWEB_ROW_GROUPS row groups of the first train file. The train file has its rows in
  crawl order, so the script finds the first row group of 2018 and takes row groups at even steps
  from there to the end. It reads only those row groups over HTTP range requests.
  prepare_corpus.py keeps only the pages of news sites from these files.
- fineweb2-hq: FineWeb2-HQ, the top 10% of the FineWeb-2 Mandarin pages by a quality classifier,
  epfml/FineWeb2-HQ (ODC-BY 1.0). Its files are in crawl order too. The script finds the first
  file of 2018 and takes the middle row group of HQ_FILES files at even steps from there to the
  end, without the embedding column.

Usage, from the worktree root:
    uv run --no-project --with huggingface_hub --with fsspec --with pyarrow python scripts/zh-lm/data/download_sources.py
"""
import os
import shutil
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

os.environ["HF_HUB_DISABLE_IMPLICIT_TOKEN"] = "1"

import pyarrow as pa
import pyarrow.parquet as pq
from huggingface_hub import HfFileSystem, hf_hub_download

ROOT = Path(__file__).resolve().parents[3]
RAW = ROOT / "build" / "zh-lm" / "data" / "raw"

FILES = [
    ("lccc", "silver/lccc", "lccc_base_train.jsonl.gz"),
    ("lccc", "silver/lccc", "lccc_base_valid.jsonl.gz"),
    ("lccc", "silver/lccc", "lccc_base_test.jsonl.gz"),
    ("crosswoz", "GEM/CrossWOZ", "data.zip"),
    ("wikipedia", "wikimedia/wikipedia", "20231101.zh/train-00002-of-00006.parquet"),
    ("fineweb2", "HuggingFaceFW/fineweb-2", "data/cmn_Hani/test/000_00000.parquet"),
] + [("kdconv", "thu-coai/kdconv", f"{domain}/{split}.json") for domain in ("film", "music", "travel") for split in ("train", "dev", "test")]

FINEWEB_TRAIN_FILE = "datasets/HuggingFaceFW/fineweb-2/data/cmn_Hani/train/000_00000.parquet"
FINEWEB_FIRST_DUMP = "CC-MAIN-2018"
FINEWEB_ROW_GROUPS = 500
FINEWEB_COLUMNS = ["id", "dump", "url", "date", "text"]
HQ_FOLDER = "datasets/epfml/FineWeb2-HQ/cmn_Hani"
HQ_FILES = 64
HQ_COLUMNS = ["id", "dump", "url", "date", "text", "quality_score"]
DOWNLOAD_THREADS = 8


def local_name(repo: str, filename: str) -> str:
    return filename.replace("/", "-")


def download_files():
    for folder, repo, filename in FILES:
        target = RAW / folder / local_name(repo, filename)
        if target.exists():
            print(f"have {target.relative_to(ROOT)}")
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        cached = hf_hub_download(repo, filename, repo_type="dataset", token=False, cache_dir=RAW / ".hf-cache")
        shutil.copyfile(cached, target)
        print(f"got  {target.relative_to(ROOT)} {target.stat().st_size} bytes")


def first_dump(fs, index: int) -> str:
    with fs.open(FINEWEB_TRAIN_FILE, "rb") as handle:
        return pq.ParquetFile(handle).read_row_group(index, columns=["dump"]).column(0)[0].as_py()


def download_fineweb_subset():
    target = RAW / "fineweb2" / "train-000_00000-subset.parquet"
    if target.exists():
        print(f"have {target.relative_to(ROOT)}")
        return
    fs = HfFileSystem(token=False)
    with fs.open(FINEWEB_TRAIN_FILE, "rb") as handle:
        count = pq.ParquetFile(handle).metadata.num_row_groups
    # Binary search for the first row group whose first row comes from 2018 or later.
    low, high = 0, count - 1
    while low < high:
        middle = (low + high) // 2
        if first_dump(fs, middle) >= FINEWEB_FIRST_DUMP:
            high = middle
        else:
            low = middle + 1
    start = low
    step = (count - start) / FINEWEB_ROW_GROUPS
    chosen = sorted({start + int(step * number) for number in range(FINEWEB_ROW_GROUPS)})
    print(f"fineweb2 train file: {count} row groups, 2018 starts at {start}, taking {len(chosen)}")

    def read(index):
        with fs.open(FINEWEB_TRAIN_FILE, "rb", block_size=4 * 1024 * 1024) as handle:
            return pq.ParquetFile(handle).read_row_group(index, columns=FINEWEB_COLUMNS)

    partial = target.with_suffix(".partial")
    writer = None
    with ThreadPoolExecutor(DOWNLOAD_THREADS) as pool:
        for number, table in enumerate(pool.map(read, chosen)):
            if writer is None:
                writer = pq.ParquetWriter(partial, table.schema, compression="zstd")
            writer.write_table(table)
            if number % 50 == 0:
                print(f"  row group {number}/{len(chosen)}")
    writer.close()
    partial.rename(target)
    print(f"got  {target.relative_to(ROOT)} {target.stat().st_size} bytes")


def download_hq_subset():
    target = RAW / "fineweb2-hq" / "cmn_Hani-subset.parquet"
    if target.exists():
        print(f"have {target.relative_to(ROOT)}")
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    fs = HfFileSystem(token=False)
    files = sorted(entry["name"] for entry in fs.ls(HQ_FOLDER, detail=True) if entry["name"].endswith(".parquet"))

    def first_dump_of(name):
        with fs.open(name, "rb") as handle:
            return pq.ParquetFile(handle).read_row_group(0, columns=["dump"]).column(0)[0].as_py()

    low, high = 0, len(files) - 1
    while low < high:
        middle = (low + high) // 2
        if first_dump_of(files[middle]) >= FINEWEB_FIRST_DUMP:
            high = middle
        else:
            low = middle + 1
    start = low
    step = (len(files) - start) / HQ_FILES
    chosen = sorted({files[start + int(step * number)] for number in range(HQ_FILES)})
    print(f"fineweb2-hq: {len(files)} files, 2018 starts at file {start}, taking the middle row group of {len(chosen)}")

    def read(name):
        with fs.open(name, "rb", block_size=4 * 1024 * 1024) as handle:
            parquet = pq.ParquetFile(handle)
            return parquet.read_row_group(parquet.metadata.num_row_groups // 2, columns=HQ_COLUMNS)

    partial = target.with_suffix(".partial")
    writer = None
    with ThreadPoolExecutor(DOWNLOAD_THREADS) as pool:
        for number, table in enumerate(pool.map(read, chosen)):
            if writer is None:
                writer = pq.ParquetWriter(partial, table.schema, compression="zstd")
            writer.write_table(table)
    writer.close()
    partial.rename(target)
    print(f"got  {target.relative_to(ROOT)} {target.stat().st_size} bytes")


def main():
    pa.set_cpu_count(4)
    download_files()
    download_fineweb_subset()
    download_hq_subset()


if __name__ == "__main__":
    main()
