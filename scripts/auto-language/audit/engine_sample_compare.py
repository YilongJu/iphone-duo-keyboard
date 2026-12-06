"""Compares the engine features of audit/engine_sample.sh with the stored feature table.

Every column other than the ns_* timing columns must match the stored text exactly.

Usage, from the worktree root:
    PYTHONUTF8=1 uv run python scripts/auto-language/audit/engine_sample_compare.py SAMPLE_FOLDER
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def read(path):
    lines = path.read_text(encoding="utf-8").splitlines()
    header = lines[0].split("\t")
    rows = {}
    for line in lines[1:]:
        fields = line.split("\t")
        rows[fields[0]] = dict(zip(header, fields))
    return header, rows


def main():
    sample_header, sample = read(Path(sys.argv[1]) / "sample.out")
    stored_header, stored = read(ROOT / "predictions" / "engine_native_features.test.tsv")
    if sample_header != stored_header:
        raise SystemExit(f"headers differ: {sample_header} vs {stored_header}")
    columns = [name for name in sample_header if name != "key" and not name.startswith("ns_")]
    differing = []
    for key, row in sample.items():
        for name in columns:
            if row[name] != stored[key][name]:
                differing.append((key, name, row[name], stored[key][name]))
    print(f"{len(sample)} sampled segments, {len(columns)} columns compared, {len(differing)} differing cells")
    for item in differing[:20]:
        print("  ", item)


if __name__ == "__main__":
    main()
