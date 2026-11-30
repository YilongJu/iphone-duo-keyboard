"""Checks one ids-mode model folder before the full scoring, and compares start tokens.

The script runs three checks and writes build/zh-lm/bench/checks/NAME.json:
 (a) load: zh_score loads model.Q4_K_M.gguf in "ids" mode and scores the first 20 unique dev
     requests of zh-context.dev (the driver line of bench_common.Request) with finite values.
 (b) ids: for the first 200 unique zh-context.dev requests with a non-empty context, the adapter
     ids of the context and of each candidate must (1) equal AutoTokenizer.encode of the text,
     (2) decode back to the same text, (3) lie inside the GGUF vocabulary, and (4) equal the ids
     that zh_score "tokens" mode (the llama.cpp b4846 tokenizer of the GGUF) gives, after the
     start token that zh_score puts first.
 (c) start token: a slice of 600 dev cases (the pooled cases of zh-context.dev and tatoeba.dev,
     ordered by sha1 of the case id, first 600) is scored once per start-token variant. Each
     variant is tuned on the slice with the grid and the rule of evaluate.py; the script records
     the best top-1 count, the chosen setting, the engine's top-1 count, and the mean log
     probability of the intended text where the engine lists it.
     Variants: "ID" (that id before every context), and "none" (no start id when the context is
     not empty; zh_score's ids mode needs one id or more before the candidates, so a case with an
     empty context then takes the id given as --empty-start).

Usage, from PowerShell:
    wsl.exe -d Ubuntu -- bash /mnt/d/Github/iphone-duo-keyboard/build/worktrees/zh-lm/scripts/zh-lm/bench/model_checks/check_ids_model.sh NAME --variants 151643,151644,none --empty-start 151643
"""
import argparse
import hashlib
import json
import math
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bench_common import (BENCH, MAX_CONTEXT_IDS, Adapter, Request, ZhScore, load_spec,  # noqa: E402
                          parse_answer, read_list)
from evaluate import M_GRID, W_GRID, Cases, tune  # noqa: E402

THREADS = 12
SLICE = 600


def unique_requests(cases, need_context: bool, count: int):
    seen, out = set(), []
    for case in cases:
        if need_context and not case["context"]:
            continue
        key = (case["context"], tuple(case["candidates"]))
        if case["candidates"] and key not in seen:
            seen.add(key)
            out.append(case)
        if len(out) == count:
            break
    if len(out) != count:
        raise SystemExit(f"only {len(out)} requests found")
    return out


def check_load(spec, request, out):
    cases = unique_requests(read_list("zh-context.dev"), False, 20)
    process = ZhScore(spec["gguf"], THREADS, ["ids"], out / "load.zh_score.err")
    lines = [request.line(case["context"], case["candidates"]) for case in cases]
    values = []
    for case, answer in zip(cases, process.run(lines)):
        logprobs, _ = parse_answer(answer, len(case["candidates"]))
        values += logprobs
    bad = [value for value in values if not math.isfinite(value)]
    return {"requests": len(cases), "values": len(values), "not_finite": len(bad), "ready": process.ready,
            "min": min(values), "max": max(values), "first_answer_values": values[:8]}


def check_ids(spec, adapter, out):
    from transformers import AutoTokenizer
    tokenizer = AutoTokenizer.from_pretrained(spec["hf_local_dir"], local_files_only=True, trust_remote_code=False)
    cases = unique_requests(read_list("zh-context.dev"), True, 200)
    process = ZhScore(spec["gguf"], 1, ["tokens"], out / "tokens.zh_score.err")
    vocabulary = int(process.ready["vocabulary"])
    zh_start = int(process.ready["start"])
    lines = ["\t".join([case["context"], *case["candidates"]]) for case in cases]
    counts = {"fields": 0, "hf_encode": 0, "round_trip": 0, "outside_vocabulary": 0, "zh_score_tokens": 0}
    examples = []
    for case, answer in zip(cases, process.run(lines)):
        got = [[int(value) for value in field.split(" ")] for field in answer.split("\t")]
        if got[0][0] != zh_start:
            raise SystemExit(f"zh_score tokens mode did not start with {zh_start}: {got[0][:3]}")
        got[0] = got[0][1:]
        texts = [case["context"], *case["candidates"]]
        for index, text in enumerate(texts):
            counts["fields"] += 1
            ids = adapter.encode(text)
            want_llama = ids[-MAX_CONTEXT_IDS:] if index == 0 else ids
            failures = []
            if ids != tokenizer.encode(text, add_special_tokens=False):
                counts["hf_encode"] += 1
                failures.append("hf_encode")
            if tokenizer.decode(ids) != text:
                counts["round_trip"] += 1
                failures.append("round_trip")
            if any(not 0 <= value < vocabulary for value in ids):
                counts["outside_vocabulary"] += 1
                failures.append("outside_vocabulary")
            if got[index] != want_llama:
                counts["zh_score_tokens"] += 1
                failures.append("zh_score_tokens")
            if failures and len(examples) < 20:
                examples.append({"id": case["id"], "field": index, "text": text, "failures": failures,
                                 "adapter": ids, "zh_score": got[index]})
    return {"requests": len(cases), **counts, "gguf_vocabulary": vocabulary, "zh_score_start": zh_start,
            "first_differences": examples}


def slice_cases():
    pooled = read_list("zh-context.dev") + read_list("tatoeba.dev")
    pooled.sort(key=lambda case: hashlib.sha1(case["id"].encode("utf-8")).hexdigest())
    return pooled[:SLICE]


def score_variant(spec, adapter, cases, variant, empty_start, out):
    groups = {}
    for case in cases:
        if case["candidates"]:
            groups.setdefault((case["context"], tuple(case["candidates"])), []).append(case)
    keys = list(groups)
    lines = []
    for context, candidates in keys:
        context_ids = adapter.encode(context)[-MAX_CONTEXT_IDS:] if context else []
        if variant == "none":
            first = context_ids if context_ids else [empty_start]
        else:
            first = [int(variant), *context_ids]
        fields = [" ".join(map(str, first))]
        for candidate in candidates:
            ids = adapter.encode(candidate)
            if not 1 <= len(ids) <= 128:
                raise SystemExit(f"the candidate {candidate!r} gives {len(ids)} ids")
            fields.append(" ".join(map(str, ids)))
        lines.append("\t".join(fields))
    # The answers go to a cache, one line per request, so a stopped run goes on where it stopped.
    cache = out / f"slice-{variant}.jsonl"
    done = {}
    if cache.exists():
        with open(cache, encoding="utf-8") as file:
            for row in map(json.loads, file):
                done[row["line"]] = row["logprobs"]
    todo = [index for index, line in enumerate(lines) if line not in done]
    print(f"c {variant}: {len(lines)} requests, {len(lines) - len(todo)} cached", flush=True)
    if todo:
        process = ZhScore(spec["gguf"], THREADS, ["ids"], out / f"slice-{variant}.zh_score.err")
        with open(cache, "a", encoding="utf-8", newline="\n") as file:
            for index, answer in zip(todo, process.run([lines[index] for index in todo])):
                logprobs, _ = parse_answer(answer, len(keys[index][1]))
                done[lines[index]] = logprobs
                file.write(json.dumps({"line": lines[index], "logprobs": logprobs}) + "\n")
                file.flush()
    scores = {}
    for line, (context, candidates) in zip(lines, keys):
        for case in groups[(context, candidates)]:
            scores[case["id"]] = done[line]
    return scores, len(keys)


def evaluate_slice(cases, scores):
    data = Cases.__new__(Cases)
    data.cases = cases
    width = max(len(case["candidates"]) for case in cases)
    data.engine = np.full((len(cases), width), -np.inf)
    data.lm = np.zeros((len(cases), width))
    for index, case in enumerate(cases):
        data.engine[index, :len(case["engine_scores"])] = case["engine_scores"]
        data.lm[index, :len(case["candidates"])] = scores.get(case["id"], [])
    data.has_reading = np.array([bool(case["candidates"]) for case in cases])
    data.rank = np.array([case["intended_rank"] for case in cases])
    everything = np.ones(len(cases), dtype=bool)
    settings = [(w, m) for w in W_GRID for m in M_GRID]
    (w, m), table = tune(data, everything, settings)
    engine_right = int(data.right(data.choose(0, 0)).sum())
    listed = [index for index, case in enumerate(cases) if case["intended_rank"] >= 0]
    intended_lp = [data.lm[index, cases[index]["intended_rank"]] for index in listed]
    with_context = np.array([bool(case["context"]) for case in cases])
    choice = data.choose(w, m)
    right = data.right(choice)
    return {"best_top1": table[(w, m)], "w": w, "m": m, "engine_top1": engine_right,
            "best_top1_with_context": int(right[with_context].sum()),
            "best_top1_without_context": int(right[~with_context].sum()),
            "top1_at_w_0.2_m_0": table[(0.2, 0)], "top1_at_w_0.5_m_0": table[(0.5, 0)],
            "mean_intended_logprob": float(np.mean(intended_lp)), "intended_listed": len(listed)}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("name")
    parser.add_argument("--variants", required=True)
    parser.add_argument("--empty-start", type=int, required=True)
    parser.add_argument("--skip", default="", help="comma list of a,b,c to skip")
    parser.add_argument("--threads", type=int, default=12, help="zh_score threads for checks a and c (at most 12)")
    args = parser.parse_args()
    if not 1 <= args.threads <= 12:
        raise SystemExit("--threads must be 1 to 12")
    global THREADS
    THREADS = args.threads
    spec = load_spec(args.name)
    if spec["tokenizer_mode"] != "ids":
        raise SystemExit("check_ids_model.py is for ids-mode models")
    out = BENCH / "checks" / args.name
    out.mkdir(parents=True, exist_ok=True)
    result_path = BENCH / "checks" / f"{args.name}.json"
    result = json.loads(result_path.read_text(encoding="utf-8")) if result_path.exists() else {}
    result["model"] = args.name
    skip = set(filter(None, args.skip.split(",")))
    request = Request(spec)
    adapter = request.adapter

    def save():
        result_path.write_text(json.dumps(result, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")

    if "a" not in skip:
        result["a_load"] = check_load(spec, request, out)
        print("a:", json.dumps(result["a_load"], ensure_ascii=False), flush=True)
        save()
        if result["a_load"]["not_finite"]:
            raise SystemExit("a: values that are not finite")
    if "b" not in skip:
        result["b_ids"] = check_ids(spec, adapter, out)
        print("b:", json.dumps({k: v for k, v in result["b_ids"].items() if k != "first_differences"}), flush=True)
        save()
    if "c" not in skip:
        cases = slice_cases()
        result.setdefault("c_start_token", {})
        result["c_start_token"]["slice"] = {
            "cases": len(cases), "zh_context_dev": sum(case["set"] == "zh-context.dev" for case in cases),
            "tatoeba_dev": sum(case["set"] == "tatoeba.dev" for case in cases),
            "with_context": sum(bool(case["context"]) for case in cases),
            "rule": "pooled zh-context.dev + tatoeba.dev, sorted by sha1(id) hex, first 600",
            "empty_context_start_for_none": args.empty_start}
        for variant in args.variants.split(","):
            scores, requests = score_variant(spec, adapter, cases, variant, args.empty_start, out)
            summary = evaluate_slice(cases, scores)
            summary["requests"] = requests
            result["c_start_token"][variant] = summary
            print(f"c {variant}:", json.dumps(summary), flush=True)
            save()


if __name__ == "__main__":
    main()
