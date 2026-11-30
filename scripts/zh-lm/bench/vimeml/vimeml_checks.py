"""Checks of vimeml-tiny-zh-v1 before the full scoring. Output: build/zh-lm/bench/checks/NAME.checks.json

1. module: the weights load into our module with strict names and the manifest's weight count;
   the fused attention (scaled_dot_product_attention) and a written-out causal attention give the
   same logits; the README's example context ranks its two candidates.
2. finite: 20 unique zh-context.dev requests give 8 finite scores each.
3. tokenizer: 200 zh-context.dev requests with context. For every context and candidate, the ids
   of the adapter (sentencepiece) equal the ids of an independent Unigram tokenizer of the
   `tokenizers` package built from the same pieces and scores; decode(ids) gives the text back;
   no id is <unk>. The script also counts the requests where joint tokenization of
   context + candidate differs from the separate ids (the scoring rule uses separate ids).
4. start: a 600-case dev slice (440 zh-context.dev + 160 tatoeba.dev, first by SHA-1 of the case
   id, the pooled dev ratio) is scored with each start id in START_CHOICES; w and m are tuned on the
   slice with the grid and tie rule of evaluate.py, and the right top-1 count is recorded.
5. cpu_time: the 500 requests of speed.py (32-character context, 8 readings), one request per
   model call (8 rows padded), PyTorch FP32 on 2 threads, after one warm pass.

Run from PowerShell (Windows Python of the worktree lm-domain); the process pins itself to cores
0-15 at below-normal priority and uses at most 8 threads:
    D:\\...\\venv\\Scripts\\python.exe -I D:\\...\\scripts\\zh-lm\\bench\\vimeml\\vimeml_checks.py NAME
"""
import hashlib
import json
import math
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import numpy as np  # noqa: E402
import torch  # noqa: E402

from bench_common import BENCH, read_list  # noqa: E402
from speed import requests as speed_requests  # noqa: E402
from vimeml_model import (Tokenizer, build_rows, load_model, load_spec_pytorch, pin_process,  # noqa: E402
                          score_requests, score_rows, windows_path)

W_GRID = [0, 0.1, 0.2, 0.3, 0.5, 0.75, 1, 1.5, 2, 3]
M_GRID = [0, 1, 2, 4, 8]
START_CHOICES = {2: "<s> (BOS, as in training)", 3: "</s> (EOS)", 7: "newline piece"}


def by_hash(cases):
    return sorted(cases, key=lambda case: hashlib.sha1(case["id"].encode("utf-8")).hexdigest())


def unique_requests(cases):
    seen, out = set(), []
    for case in cases:
        key = (case["context"], tuple(case["candidates"]))
        if case["candidates"] and key not in seen:
            seen.add(key)
            out.append((key[0], list(key[1])))
    return out


def check_module(model, tokenizer, start):
    torch.manual_seed(0)
    texts = ["我们明天一起去吃饭", "今天天气很好，我们去公园散步吧。", "The 2024 年 GDP 增长 5%"]
    worst = 0.0
    for text in texts:
        ids = torch.tensor([[start, *tokenizer.encode(text)]])
        with torch.inference_mode():
            model.set_manual_attention(False)
            fused = model(ids)
            model.set_manual_attention(True)
            manual = model(ids)
            model.set_manual_attention(False)
        worst = max(worst, float((fused - manual).abs().max()))
    # Padding check: a row padded on the right gives the same logits at its real positions.
    ids = [start, *tokenizer.encode(texts[1])]
    with torch.inference_mode():
        alone = model(torch.tensor([ids]))
        padded = model(torch.tensor([ids + [0] * 20]))[:, :len(ids)]
    pad_diff = float((alone - padded).abs().max())
    example = score_requests(model, tokenizer, [("我们明天一起去", ["吃饭", "迟返"])], start, "cpu")[0][0]
    result = {"fused_vs_manual_attention_max_abs_logit_diff": worst, "right_padding_max_abs_logit_diff": pad_diff,
              "readme_example": {"context": "我们明天一起去", "吃饭": example[0], "迟返": example[1]}}
    if worst > 1e-3 or pad_diff > 1e-3 or not example[0] > example[1]:
        raise SystemExit(f"module check failed: {result}")
    return result


def check_finite(model, tokenizer, start):
    chosen = [r for r in unique_requests(by_hash(read_list("zh-context.dev"))) if r[0]][:20]
    answers = score_requests(model, tokenizer, chosen, start, "cpu")
    values = [v for logprobs, *_ in answers for v in logprobs]
    if len(values) != 160 or not all(math.isfinite(v) for v in values):
        raise SystemExit("finite check failed")
    return {"requests": len(chosen), "values": len(values), "all_finite": True,
            "min": min(values), "max": max(values),
            "first": {"context": chosen[0][0], "candidates": chosen[0][1], "lm_logprobs": answers[0][0]}}


def independent_unigram(tokenizer):
    """A Unigram tokenizer of the `tokenizers` package from the pieces and scores of the .model file."""
    from tokenizers import Tokenizer as HfTokenizer, models, normalizers, pre_tokenizers
    processor = tokenizer.processor
    vocabulary = [(processor.id_to_piece(i), processor.get_score(i)) for i in range(processor.get_piece_size())]
    built = HfTokenizer(models.Unigram(vocabulary, unk_id=processor.unk_id(), byte_fallback=True))
    built.normalizer = normalizers.Replace(" ", "\u2581")
    built.pre_tokenizer = pre_tokenizers.Metaspace(replacement="\u2581", prepend_scheme="never", split=True)
    return built


def check_tokenizer(tokenizer):
    built = independent_unigram(tokenizer)
    chosen = [r for r in unique_requests(by_hash(read_list("zh-context.dev"))) if r[0]][:200]
    texts = [text for context, candidates in chosen for text in [context, *candidates]]
    differ, ties, not_round_trip, unknown, examples = 0, 0, 0, 0, []
    unk = tokenizer.processor.unk_id()
    for text in texts:
        ours = tokenizer.encode(text)
        theirs = built.encode(text, add_special_tokens=False).ids
        if ours != theirs:
            # A difference is a tie of the Unigram search when both lists hold the same pieces in
            # another order and so the same total piece score; any other difference fails.
            score = lambda ids: sum(tokenizer.processor.get_score(i) for i in ids)  # noqa: E731
            tie = sorted(ours) == sorted(theirs) and abs(score(ours) - score(theirs)) < 1e-4
            ties += tie
            differ += not tie
            if len(examples) < 5:
                examples.append({"text": text, "sentencepiece": ours, "tokenizers": theirs, "equal_score_tie": tie,
                                 "pieces_sentencepiece": [tokenizer.processor.id_to_piece(i) for i in ours],
                                 "pieces_tokenizers": [tokenizer.processor.id_to_piece(i) for i in theirs]})
        if tokenizer.processor.decode(ours) != text:
            not_round_trip += 1
        unknown += ours.count(unk)
    joint_differs = 0
    pairs = 0
    for context, candidates in chosen:
        context_ids = tokenizer.encode(context)
        for candidate in candidates:
            pairs += 1
            joint_differs += tokenizer.encode(context + candidate) != context_ids + tokenizer.encode(candidate)
    result = {"requests": len(chosen), "texts": len(texts), "id_lists_that_differ": differ,
              "id_lists_that_differ_by_an_equal_score_tie": ties,
              "texts_that_do_not_round_trip": not_round_trip, "unk_ids": unknown, "difference_examples": examples,
              "context_candidate_pairs": pairs, "pairs_where_joint_tokenization_differs": joint_differs}
    if differ or not_round_trip or unknown:
        raise SystemExit(f"tokenizer check failed: {json.dumps(result, ensure_ascii=False)}")
    return result


def tune(engine, lm, rank):
    table = {}
    for w in W_GRID:
        combined = np.where(np.isfinite(engine), engine + w * lm, -np.inf)
        best = np.argmax(combined, axis=1)
        top = combined[np.arange(len(engine)), best]
        for m in M_GRID:
            choice = np.where(top > combined[:, 0] + m, best, 0)
            table[(w, m)] = int((choice == rank).sum())
    setting = max(table, key=lambda s: (table[s], -s[0], s[1]))
    return setting, table[setting]


def check_start(model, tokenizer):
    zh = by_hash([c for c in read_list("zh-context.dev") if c["candidates"]])[:440]
    ta = by_hash([c for c in read_list("tatoeba.dev") if c["candidates"]])[:160]
    cases = zh + ta
    width = max(len(c["candidates"]) for c in cases)
    engine = np.full((len(cases), width), -np.inf)
    for i, case in enumerate(cases):
        engine[i, :len(case["engine_scores"])] = case["engine_scores"]
    rank = np.array([c["intended_rank"] for c in cases])
    requests = unique_requests(cases)
    out = {"cases": len(cases), "zh-context.dev": len(zh), "tatoeba.dev": len(ta),
           "with_context": sum(bool(c["context"]) for c in cases),
           "engine_top1": int((rank == 0).sum()), "oracle": int((rank >= 0).sum()),
           "engine_right_with_context": int(((rank == 0) & np.array([bool(c["context"]) for c in cases])).sum()),
           "starts": {}}
    for start, label in START_CHOICES.items():
        answers = dict(zip([(c, tuple(k)) for c, k in requests], score_requests(model, tokenizer, requests, start, "cpu")))
        lm = np.zeros_like(engine)
        for i, case in enumerate(cases):
            lm[i, :len(case["candidates"])] = answers[(case["context"], tuple(case["candidates"]))][0]
        (w, m), right = tune(engine, lm, rank)
        combined = np.where(np.isfinite(engine), engine + w * lm, -np.inf)
        best = np.argmax(combined, axis=1)
        choice = np.where(combined[np.arange(len(cases)), best] > combined[:, 0] + m, best, 0)
        context_mask = np.array([bool(c["context"]) for c in cases])
        out["starts"][str(start)] = {"label": label, "w": w, "m": m, "top1_right": right,
                                     "top1_share": right / len(cases),
                                     "right_with_context": int(((choice == rank) & context_mask).sum()),
                                     "right_without_context": int(((choice == rank) & ~context_mask).sum())}
    return out


def check_cpu_time(model, tokenizer, start):
    torch.set_num_threads(2)
    chosen = speed_requests()
    for _ in range(2):  # warm, then measured
        times, tokens = [], []
        for context, candidates in chosen:
            began = time.perf_counter()
            context_ids = tokenizer.encode(context)
            candidate_ids = [tokenizer.encode(c) for c in candidates]
            sequences, _ = build_rows(context_ids, candidate_ids, start)
            score_rows(model, [(s, len(ids)) for s, ids in zip(sequences, candidate_ids)], "cpu")
            times.append((time.perf_counter() - began) * 1000)
            tokens.append(1 + len(context_ids) + sum(len(ids) for ids in candidate_ids))
    torch.set_num_threads(8)
    times.sort()
    return {"requests": len(chosen), "threads": 2, "runtime": f"PyTorch {torch.__version__} FP32 CPU, Windows",
            "method": "one call per request: 8 rows of start + context + reading, right-padded, no key-value cache",
            "median_ms": statistics.median(times), "p95_ms": times[int(0.95 * len(times)) - 1],
            "tokens_per_request_mean": statistics.mean(tokens), "tokens_per_request_median": statistics.median(tokens)}


def main():
    if len(sys.argv) != 2:
        raise SystemExit("usage: vimeml_checks.py NAME")
    name = sys.argv[1]
    sys.stdout.reconfigure(encoding="utf-8")
    pin_process()
    torch.set_num_threads(8)
    spec = load_spec_pytorch(name)
    model = load_model(Path(windows_path(spec["weights_dir"])), spec["weights_sha256"])
    tokenizer = Tokenizer(Path(windows_path(spec["tokenizer"].partition(":")[2])))
    start = spec["start_token_id"]
    result = {"model": name, "start_token_id": start, "params": spec["params"]}
    for key, run in [("module", lambda: check_module(model, tokenizer, start)),
                     ("finite", lambda: check_finite(model, tokenizer, start)),
                     ("tokenizer", lambda: check_tokenizer(tokenizer)),
                     ("start", lambda: check_start(model, tokenizer)),
                     ("cpu_time", lambda: check_cpu_time(model, tokenizer, start))]:
        began = time.time()
        result[key] = run()
        print(f"{key} done in {time.time() - began:.1f} s: {json.dumps(result[key], ensure_ascii=False)[:600]}", flush=True)
    out = BENCH / "checks"
    out.mkdir(parents=True, exist_ok=True)
    (out / f"{name}.checks.json").write_text(json.dumps(result, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
