"""Checks that train_zh.py builds the same id rows as the benchmark scores.

For each model, the first 200 unique (context, candidates) requests of zh-context.dev and of
tatoeba.dev are cut two ways:
  train_zh.py:  list_unit(kind, Encoder(kind), case)["rows"]
  benchmark:    GPT-2   bench_common.Request(spec).line(context, candidates), read back as
                        start + context ids, then each candidate's ids (the zh_score ids-mode line)
                vimeml  vimeml_model.score_requests' rows: vimeml_model.build_rows over
                        vimeml_model.Tokenizer ids
Every row must be equal, and every candidate count must equal the bench candidate id count. The
script reads the dev lists only to compare ids; it chooses nothing. Output: check_rows.json beside
this script. Exit code 1 on a difference.

Usage (Windows venv of the worktree lm-domain, light CPU work, 1 thread):
    & D:\\...\\venv\\Scripts\\python.exe -I D:\\...\\scripts\\zh-lm\\finetune\\check_rows\\check_rows.py
"""
import json
import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import train_zh  # noqa: E402  (sets 4 threads; this script uses 1)

import torch  # noqa: E402

from bench_common import Request, load_spec, read_list  # noqa: E402
import vimeml_model  # noqa: E402

REQUESTS_PER_SET = 200
SETS = ["zh-context.dev", "tatoeba.dev"]


def requests_of(set_name: str) -> list[dict]:
    out, seen = [], set()
    for case in read_list(set_name):
        key = (case["context"], tuple(case["candidates"]))
        if case["candidates"] and key not in seen:
            seen.add(key)
            out.append(case)
        if len(out) == REQUESTS_PER_SET:
            break
    return out


def bench_rows(name: str, spec: dict, case: dict, request, tokenizer) -> tuple[list[list[int]], list[int]]:
    if train_zh.MODEL_KINDS[name] == "gpt2":
        fields = [list(map(int, field.split())) for field in request.line(case["context"], case["candidates"]).split("\t")]
        return [fields[0] + ids for ids in fields[1:]], [len(ids) for ids in fields[1:]]
    context = tokenizer.encode(case["context"])
    candidates = [tokenizer.encode(text) for text in case["candidates"]]
    rows, _ = vimeml_model.build_rows(context, candidates, spec["start_token_id"])
    return rows, [len(ids) for ids in candidates]


def main():
    torch.set_num_threads(1)
    report, failed = {}, False
    for name in sorted(train_zh.MODEL_KINDS):
        spec = load_spec(name)
        kind_class = train_zh.Gpt2Kind if train_zh.MODEL_KINDS[name] == "gpt2" else train_zh.VimemlKind
        kind = kind_class(spec, "full")
        encode = train_zh.Encoder(kind)
        windows_spec = dict(spec)
        adapter_kind, _, adapter_path = spec["tokenizer"].partition(":")
        windows_spec["tokenizer"] = f"{adapter_kind}:{vimeml_model.windows_path(adapter_path)}"
        request = Request(windows_spec) if train_zh.MODEL_KINDS[name] == "gpt2" else None
        tokenizer = None if request else vimeml_model.Tokenizer(Path(windows_spec["tokenizer"].partition(":")[2]))
        counts = {}
        for set_name in SETS:
            rows_checked, differences = 0, []
            for case in requests_of(set_name):
                unit = train_zh.list_unit(kind, encode, {**case, "intended_rank": 0})
                expected, expected_counts = bench_rows(name, spec, case, request, tokenizer)
                ours = [row.tolist() for row in unit["rows"]]
                rows_checked += len(ours)
                if ours != expected or unit["counts"] != expected_counts:
                    differences.append(case["id"])
            counts[set_name] = {"requests": REQUESTS_PER_SET, "rows": rows_checked, "different": len(differences),
                                "first_different": differences[:5]}
            failed |= bool(differences)
        report[name] = counts
        print(name, json.dumps(counts), flush=True)
        del kind
    (HERE / "check_rows.json").write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    os.environ["OMP_NUM_THREADS"] = "1"
    main()
