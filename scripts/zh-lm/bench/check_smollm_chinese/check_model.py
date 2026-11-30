"""Checks the model folder of smollm-chinese-180m (ids mode) and chooses its start token.

(a) zh_score loads model.Q4_K_M.gguf and scores 20 zh-context.dev requests in ids mode. Every value
    must be finite and below 0, and every token count must equal the length of the adapter's ids.
(b) The adapter of spec.json (the no-prefix copy of the HF tokenizer) against two other cuts of
    the same 200 zh-context.dev requests (the first 200 unique non-empty contexts):
      - sentencepiece (C++) with tokenizer.model and add_dummy_prefix switched off: must agree
        on every field, or the script stops;
      - the stock HF tokenizer: counts how often it puts a lone "▁" first (the leading space marker);
      - llama.cpp b4846 (zh_score "tokens" mode, from the GGUF): differences are counted only.
    Also: no candidate's first id may be a piece that starts with "▁".
(c) The start token on a 600-case dev slice: the pooled cases of zh-context.dev and tatoeba.dev,
    sorted by sha1 of the id, first 600. Each variant is scored with zh_score (THREADS) and
    tuned on the slice over the grid of evaluate.py (top-1 count, tie to smaller w, then larger m).

Usage: wsl.exe -d Ubuntu -- bash /mnt/d/Github/iphone-duo-keyboard/build/worktrees/zh-lm/scripts/zh-lm/bench/check_smollm_chinese/check_model.sh
"""
import hashlib
import json
import math
import os
import sys
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from bench_common import MAX_CONTEXT_IDS, Adapter, ZhScore, load_spec, parse_answer, read_list  # noqa: E402

NAME = "smollm-chinese-180m"
W_GRID = [0, 0.1, 0.2, 0.3, 0.5, 0.75, 1, 1.5, 2, 3]
M_GRID = [0, 1, 2, 4, 8]
OUT = HERE / "outputs"
# zh_score threads for (a) and (c). 12 by the harness; set ZH_THREADS lower when other zh_score jobs share cores 0-15.
THREADS = int(os.environ["ZH_THREADS"]) if "ZH_THREADS" in os.environ else 12
MARK = "▁"


def first_requests(count):
    requests, seen = [], set()
    for case in read_list("zh-context.dev"):
        if case["context"] and case["context"] not in seen:
            seen.add(case["context"])
            requests.append(case)
        if len(requests) == count:
            return requests
    raise SystemExit(f"fewer than {count} requests")


def sp_reference(hf_dir):
    import sentencepiece as spm
    from sentencepiece import sentencepiece_model_pb2 as pb
    proto = pb.ModelProto()
    proto.ParseFromString((Path(hf_dir) / "tokenizer.model").read_bytes())
    spec = proto.normalizer_spec
    info = {"name": spec.name, "add_dummy_prefix": spec.add_dummy_prefix,
            "remove_extra_whitespaces": spec.remove_extra_whitespaces,
            "byte_fallback": proto.trainer_spec.byte_fallback}
    spec.add_dummy_prefix = False
    processor = spm.SentencePieceProcessor()
    processor.LoadFromSerializedProto(proto.SerializeToString())
    return processor, info


def check_a(spec, adapter, start):
    cases = first_requests(20)
    lines, lengths = [], []
    for case in cases:
        context = [start, *adapter.encode(case["context"])[-MAX_CONTEXT_IDS:]]
        fields = [" ".join(map(str, context))]
        for candidate in case["candidates"]:
            ids = adapter.encode(candidate)
            fields.append(" ".join(map(str, ids)))
        lengths.append([len(field.split(" ")) for field in fields[1:]])
        lines.append("\t".join(fields))
    process = ZhScore(spec["gguf"], THREADS, ["ids"], OUT / "a.zh_score.err")
    values, bad = [], []
    for case, want, answer in zip(cases, lengths, process.run(lines)):
        logprobs, tokens = parse_answer(answer, len(case["candidates"]))
        values += logprobs
        if tokens != want or not all(math.isfinite(v) and v < 0 for v in logprobs):
            bad.append({"id": case["id"], "logprobs": logprobs, "tokens": tokens, "want": want})
    result = {"requests": len(cases), "values": len(values), "bad": bad, "ready": process.ready,
              "min": min(values), "max": max(values), "mean": sum(values) / len(values)}
    if bad:
        raise SystemExit(f"(a) failed: {bad[:3]}")
    return result


def check_b(spec, adapter, stock, sp, sp_info):
    cases = first_requests(200)
    fields = sp_diff = stock_lone = stock_other = 0
    sp_examples, candidate_mark, joint_diff = [], [], 0
    pieces = adapter.tokenizer.convert_ids_to_tokens
    for case in cases:
        texts = [case["context"], *case["candidates"]]
        for index, text in enumerate(texts):
            fields += 1
            ours = adapter.encode(text)
            ref = sp.encode(text)
            if ours != ref:
                sp_diff += 1
                if len(sp_examples) < 20:
                    sp_examples.append({"id": case["id"], "field": index, "text": text, "adapter": ours, "sentencepiece": ref})
            if index > 0:
                if pieces(ours[0]).startswith(MARK):
                    candidate_mark.append({"id": case["id"], "text": text, "pieces": pieces(ours)})
                full = stock.encode(text, add_special_tokens=False)
                if full[:1] == [stock.convert_tokens_to_ids(MARK)] and full[1:] == ours:
                    stock_lone += 1
                else:
                    stock_other += 1
        for candidate in case["candidates"]:
            if adapter.encode(case["context"] + candidate) != adapter.encode(case["context"]) + adapter.encode(candidate):
                joint_diff += 1
    # llama.cpp b4846 cut of the same requests, from the GGUF vocabulary.
    process = ZhScore(spec["gguf"], 1, ["tokens"], OUT / "b.zh_score.err")
    lines = ["\t".join([case["context"], *case["candidates"]]) for case in cases]
    llama_ctx_diff = llama_cand_diff = 0
    llama_examples = []
    for case, answer in zip(cases, process.run(lines)):
        got = [[int(v) for v in field.split(" ")] for field in answer.split("\t")]
        if got[0][1:] != adapter.encode(case["context"])[-MAX_CONTEXT_IDS:]:
            llama_ctx_diff += 1
            if len(llama_examples) < 5:
                llama_examples.append({"text": case["context"], "llama": pieces(got[0][1:]),
                                       "adapter": pieces(adapter.encode(case["context"])[-MAX_CONTEXT_IDS:])})
        for candidate, ids in zip(case["candidates"], got[1:]):
            if ids != adapter.encode(candidate):
                llama_cand_diff += 1
                if len(llama_examples) < 10:
                    llama_examples.append({"text": candidate, "llama": pieces(ids), "adapter": pieces(adapter.encode(candidate))})
    result = {"requests": len(cases), "fields": fields, "sentencepiece_reference": sp_info,
              "adapter_vs_sentencepiece_differences": sp_diff, "first_differences": sp_examples,
              "candidates_whose_first_piece_starts_with_mark": len(candidate_mark),
              "candidate_mark_examples": candidate_mark[:10],
              "stock_hf_candidates_equal_lone_mark_plus_adapter": stock_lone,
              "stock_hf_candidates_other": stock_other,
              "candidates_where_joint_cut_differs_from_separate_cut": joint_diff,
              "llama_start_token": process.ready.get("start"),
              "llama_context_differences": llama_ctx_diff, "llama_candidate_differences": llama_cand_diff,
              "llama_examples": llama_examples}
    if sp_diff or candidate_mark:
        (OUT / "b.json").write_text(json.dumps(result, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        raise SystemExit(f"(b) failed: {sp_diff} sentencepiece differences, {len(candidate_mark)} marked candidates")
    return result


def slice_cases():
    pooled = read_list("zh-context.dev") + read_list("tatoeba.dev")
    pooled.sort(key=lambda case: hashlib.sha1(case["id"].encode("utf-8")).hexdigest())
    return pooled[:600]


def tune(cases, logprobs):
    width = max(len(case["candidates"]) for case in cases)
    engine = np.full((len(cases), width), -np.inf)
    lm = np.zeros((len(cases), width))
    for index, case in enumerate(cases):
        engine[index, :len(case["engine_scores"])] = case["engine_scores"]
        lm[index, :len(logprobs[index])] = logprobs[index]
    rank = np.array([case["intended_rank"] for case in cases])
    rows = np.arange(len(cases))
    table = {}
    for w in W_GRID:
        for m in M_GRID:
            combined = np.where(np.isfinite(engine), engine + w * lm, -np.inf)
            best = np.argmax(combined, axis=1)
            choice = np.where(combined[rows, best] > combined[:, 0] + m, best, 0)
            table[(w, m)] = int((choice == rank).sum())
    best = max(table, key=lambda s: (table[s], -s[0], s[1]))
    return {"cases": len(cases), "engine_right": table[(0, 0)], "best_w": best[0], "best_m": best[1],
            "right": table[best], "share": round(table[best] / len(cases), 4),
            "engine_share": round(table[(0, 0)] / len(cases), 4),
            "right_by_w_at_m0": {str(w): table[(w, 0)] for w in W_GRID}}


def check_c(spec, adapter, stock):
    cases = slice_cases()
    stock_encode = lambda text: stock.encode(text, add_special_tokens=False)  # noqa: E731
    # name: (start ids, context cut, candidate cut, needs a context)
    variants = {
        "start1_noprefix": ([1], adapter.encode, adapter.encode, False),
        "start2_noprefix": ([2], adapter.encode, adapter.encode, False),
        "none_noprefix": ([], adapter.encode, adapter.encode, True),
        "start1_stockcontext": ([1], stock_encode, adapter.encode, False),
        "start2_stockcontext": ([2], stock_encode, adapter.encode, False),
        "start1_stockboth": ([1], stock_encode, stock_encode, False),
    }
    scores = {}
    for name, (start, cut_context, cut_candidate, needs_context) in variants.items():
        chosen = [case for case in cases if case["context"] or not needs_context]
        keys, lines = {}, []
        for case in chosen:
            key = (case["context"], tuple(case["candidates"]))
            if key in keys:
                continue
            context = [*start, *cut_context(case["context"])[-MAX_CONTEXT_IDS:]]
            if not context:
                raise SystemExit(f"{name}: empty first field for {case['id']}")
            fields = [" ".join(map(str, context))] + [" ".join(map(str, cut_candidate(c))) for c in case["candidates"]]
            keys[key] = len(lines)
            lines.append("\t".join(fields))
        process = ZhScore(spec["gguf"], THREADS, ["ids"], OUT / f"c.{name}.zh_score.err")
        answers = [parse_answer(answer, len(line.split("\t")) - 1)[0] for line, answer in zip(lines, process.run(lines))]
        for values in answers:
            if not all(math.isfinite(v) for v in values):
                raise SystemExit(f"{name}: a value is not finite")
        scores[name] = {case["id"]: answers[keys[(case["context"], tuple(case["candidates"]))]] for case in chosen}
        print(f"(c) {name}: {len(lines)} requests scored", flush=True)
    with_context = [case for case in cases if case["context"]]
    result = {"slice": {"cases": len(cases),
                        "zh_context_dev": sum(case["set"] == "zh-context.dev" for case in cases),
                        "tatoeba_dev": sum(case["set"] == "tatoeba.dev" for case in cases),
                        "with_context": len(with_context),
                        "oracle": sum(case["intended_rank"] >= 0 for case in cases)},
              "full_slice": {}, "with_context_only": {}}
    for name in variants:
        if name != "none_noprefix":
            result["full_slice"][name] = tune(cases, [scores[name][case["id"]] for case in cases])
        result["with_context_only"][name] = tune(with_context, [scores[name][case["id"]] for case in with_context])
    return result


def main():
    OUT.mkdir(exist_ok=True)
    spec = load_spec(NAME)
    if spec["tokenizer_mode"] != "ids":
        raise SystemExit("this check is for the ids-mode spec")
    adapter = Adapter(spec["tokenizer"])
    from transformers import AutoTokenizer
    stock = AutoTokenizer.from_pretrained(spec["hf_local_dir"], local_files_only=True, trust_remote_code=False)
    sp, sp_info = sp_reference(spec["hf_local_dir"])
    stage = sys.argv[1] if len(sys.argv) > 1 else "abc"
    if "a" in stage:
        a = check_a(spec, adapter, spec["start_token_id"])
        (OUT / "a.json").write_text(json.dumps(a, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        print("(a)", json.dumps({k: a[k] for k in ("requests", "values", "min", "max", "mean")}), flush=True)
    if "b" in stage:
        b = check_b(spec, adapter, stock, sp, sp_info)
        (OUT / "b.json").write_text(json.dumps(b, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        print("(b)", json.dumps({k: v for k, v in b.items() if not k.endswith("examples") and k != "first_differences"}, ensure_ascii=False), flush=True)
    if "c" in stage:
        c = check_c(spec, adapter, stock)
        (OUT / "c.json").write_text(json.dumps(c, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
        print("(c)", json.dumps(c, indent=1), flush=True)


if __name__ == "__main__":
    main()
