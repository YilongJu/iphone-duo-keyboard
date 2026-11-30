"""Checks the aquila-135m model folder and chooses its start token.

(a) load: zh_score loads model.Q4_K_M.gguf in ids mode and scores the first 20 requests of
    zh-context.dev; every value must be finite.
(b) ids: for the first 200 unique non-empty contexts of zh-context.dev and their candidates, the
    ids of the spec adapter (the Qwen2.5 Hugging Face tokenizer) must equal
      1. the ids of an independent tiktoken-style encoder built from the Aquila qwen.tiktoken
         ranks (the Qwen1 split pattern, then the lowest-rank merge first), and
      2. the ids that zh_score's own tokens mode (llama.cpp, from the GGUF vocabulary) gives,
         with zh_score's start token removed from the context field.
    Every candidate must give 1 to 128 ids, and decoding the ids must give the text back.
(c) start token: a 600-case dev slice (436 of zh-context.dev and 164 of tatoeba.dev, the
    pooled dev proportion, the cases with the smallest sha1 of their id) is scored with each
    start token in 151849 (<|extra_203|>, the card's BOS), 151643 (<|endoftext|>) and 2 ('#').
    For each, w and m are tuned on the slice with the rule of evaluate.py (grid w x m; most right
    top-1 cases; a tie goes to the smaller w, then the larger m).

Writes build/zh-lm/bench/tokens/aquila-135m.json and build/zh-lm/bench/start-token/aquila-135m.json.

Usage, from PowerShell:
    wsl.exe -d Ubuntu -- bash /mnt/d/Github/iphone-duo-keyboard/build/worktrees/zh-lm/scripts/zh-lm/bench/aquila-135m/run.sh check_aquila.py
"""
import base64
import hashlib
import json
import math
import sys
from pathlib import Path

import numpy as np
import regex

from bench_common import (BENCH, MAX_CANDIDATE_IDS, MAX_CONTEXT_IDS, Adapter, Request, ZhScore, load_spec,
                          parse_answer, read_list)

NAME = "aquila-135m"
# 4 threads: other benchmark jobs share cores 0-15, and 12 spinning threads per job slowed
# zh_score to a stop (20 requests did not finish in 10 minutes).
THREADS = 4
STARTS = [151849, 151643, 2]
W_GRID = [0, 0.1, 0.2, 0.3, 0.5, 0.75, 1, 1.5, 2, 3]
M_GRID = [0, 1, 2, 4, 8]
SLICE = {"zh-context.dev": 436, "tatoeba.dev": 164}
PAT_STR = r"""(?i:'s|'t|'re|'ve|'m|'ll|'d)|[^\r\n\p{L}\p{N}]?\p{L}+|\p{N}| ?[^\s\p{L}\p{N}]+[\r\n]*|\s*[\r\n]+|\s+(?!\S)|\s+"""


class Tiktoken:
    def __init__(self, path: Path):
        self.ranks = {}
        with open(path, "rb") as file:
            for line in file:
                if line.strip():
                    token, rank = line.split()
                    self.ranks[base64.b64decode(token)] = int(rank)
        self.pattern = regex.compile(PAT_STR)

    def piece(self, raw: bytes) -> list[int]:
        if raw in self.ranks:
            return [self.ranks[raw]]
        parts = [bytes([b]) for b in raw]
        while len(parts) > 1:
            best, best_rank = None, None
            for i in range(len(parts) - 1):
                rank = self.ranks.get(parts[i] + parts[i + 1])
                if rank is not None and (best_rank is None or rank < best_rank):
                    best, best_rank = i, rank
            if best is None:
                break
            parts = parts[:best] + [parts[best] + parts[best + 1]] + parts[best + 2:]
        return [self.ranks[part] for part in parts]

    def encode(self, text: str) -> list[int]:
        ids = []
        for match in self.pattern.findall(text):
            ids += self.piece(match.encode("utf-8"))
        return ids


def check_load(spec: dict, out: Path) -> dict:
    request = Request(spec)
    cases, seen = [], set()
    for case in read_list("zh-context.dev"):
        key = (case["context"], tuple(case["candidates"]))
        if key not in seen:
            seen.add(key)
            cases.append(case)
        if len(cases) == 20:
            break
    process = ZhScore(spec["gguf"], THREADS, ["ids"], out / f"{NAME}.load.zh_score.err")
    lines = [request.line(case["context"], case["candidates"]) for case in cases]
    values = []
    for case, answer in zip(cases, process.run(lines)):
        logprobs, tokens = parse_answer(answer, len(case["candidates"]))
        values += logprobs
    finite = all(math.isfinite(value) for value in values)
    result = {"requests": len(cases), "values": len(values), "all_finite": finite, "min": min(values),
              "max": max(values), "ready": process.ready}
    print("load:", json.dumps(result), flush=True)
    if not finite:
        raise SystemExit("zh_score gave a value that is not finite")
    return result


def check_ids(spec: dict, out: Path) -> dict:
    adapter = Adapter(spec["tokenizer"])
    reference = Tiktoken(Path(spec["hf_local_dir"]) / "qwen.tiktoken")
    requests, seen = [], set()
    for case in read_list("zh-context.dev"):
        if case["context"] and case["context"] not in seen:
            seen.add(case["context"])
            requests.append(case)
        if len(requests) == 200:
            break
    process = ZhScore(spec["gguf"], 1, ["tokens"], out / f"{NAME}.tokens.zh_score.err")
    lines = ["\t".join([case["context"], *case["candidates"]]) for case in requests]
    fields, differences, longest = 0, [], 0
    for case, answer in zip(requests, process.run(lines)):
        got = [[int(value) for value in field.split(" ")] for field in answer.split("\t")]
        texts = [case["context"], *case["candidates"]]
        if len(got) != len(texts):
            differences.append({"id": case["id"], "field_count": [len(got), len(texts)]})
            continue
        for index, text in enumerate(texts):
            fields += 1
            ours = adapter.encode(text)
            tiktoken_ids = reference.encode(text)
            if index == 0:
                ours, tiktoken_ids = ours[-MAX_CONTEXT_IDS:], tiktoken_ids[-MAX_CONTEXT_IDS:]
                llama = got[0][1:]
                if got[0][0] != int(process.ready["start"]):
                    differences.append({"id": case["id"], "field": 0, "start": got[0][0]})
            else:
                llama = got[index]
                longest = max(longest, len(ours))
                if not 1 <= len(ours) <= MAX_CANDIDATE_IDS:
                    differences.append({"id": case["id"], "field": index, "length": len(ours)})
            decoded = adapter.tokenizer.decode(adapter.encode(text))
            if not (ours == tiktoken_ids == llama) or decoded != text:
                differences.append({"id": case["id"], "field": index, "text": text, "adapter": ours,
                                    "tiktoken": tiktoken_ids, "zh_score_tokens": llama, "decoded": decoded})
    result = {"requests": len(requests), "fields_compared": fields, "differences": len(differences),
              "first_differences": differences[:20], "longest_candidate_ids": longest,
              "compared": "spec adapter (Qwen2.5 HF tokenizer) == tiktoken ranks of qwen.tiktoken == zh_score tokens mode; decode round trip",
              "zh_score_tokens_start": int(process.ready["start"])}
    print("ids:", json.dumps({k: v for k, v in result.items() if k != "first_differences"}), flush=True)
    (out / f"{NAME}.json").write_text(json.dumps(result, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    if differences:
        raise SystemExit(f"{len(differences)} differences; see {out / f'{NAME}.json'}")
    return result


def choose(engine: np.ndarray, lm: np.ndarray, w: float, m: float) -> np.ndarray:
    combined = np.where(np.isfinite(engine), engine + w * lm, -np.inf)
    best = np.argmax(combined, axis=1)
    rows = np.arange(len(engine))
    return np.where(combined[rows, best] > combined[:, 0] + m, best, 0)


def start_token(spec: dict, out: Path) -> dict:
    cases = []
    for set_name, count in SLICE.items():
        chosen = sorted(read_list(set_name), key=lambda case: hashlib.sha1(case["id"].encode("utf-8")).hexdigest())[:count]
        cases += chosen
    width = max(len(case["candidates"]) for case in cases)
    engine = np.full((len(cases), width), -np.inf)
    for row, case in enumerate(cases):
        engine[row, :len(case["engine_scores"])] = case["engine_scores"]
    rank = np.array([case["intended_rank"] for case in cases])
    adapter = Adapter(spec["tokenizer"])
    context_ids = [adapter.encode(case["context"])[-MAX_CONTEXT_IDS:] for case in cases]
    candidate_ids = [[adapter.encode(c) for c in case["candidates"]] for case in cases]
    is_tatoeba = np.array([case["set"] == "tatoeba.dev" for case in cases])
    has_context = np.array([case["context"] != "" for case in cases])
    results = {"slice": {k: v for k, v in SLICE.items()}, "cases": len(cases),
               "engine_right": int((rank == 0).sum()), "oracle": int((rank >= 0).sum()), "starts": {}}
    for start in STARTS:
        lines = [" ".join(map(str, [start, *ctx])) + "\t" + "\t".join(" ".join(map(str, ids)) for ids in cands)
                 for ctx, cands in zip(context_ids, candidate_ids)]
        process = ZhScore(spec["gguf"], THREADS, ["ids"], out / f"{NAME}.start{start}.zh_score.err")
        lm = np.full((len(cases), width), -np.inf)
        for row, answer in enumerate(process.run(lines)):
            logprobs, _ = parse_answer(answer, len(cases[row]["candidates"]))
            lm[row, :len(logprobs)] = logprobs
        if not np.isfinite(lm[np.isfinite(engine)]).all():
            raise SystemExit(f"start {start}: a value is not finite")
        table = {}
        for w in W_GRID:
            for m in M_GRID:
                table[(w, m)] = int(((choose(engine, lm, w, m) == rank) & (rank >= 0)).sum())
        best = max(table, key=lambda s: (table[s], -s[0], s[1]))
        best_m0 = max([s for s in table if s[1] == 0], key=lambda s: (table[s], -s[0]))
        right = (choose(engine, lm, *best) == rank) & (rank >= 0)
        intended = np.array([lm[i, rank[i]] if rank[i] >= 0 else np.nan for i in range(len(cases))])
        lm_top = np.argmax(lm, axis=1)
        results["starts"][str(start)] = {
            "best_w": best[0], "best_m": best[1], "right": table[best], "share": table[best] / len(cases),
            "right_tatoeba": int(right[is_tatoeba].sum()), "right_with_context": int(right[has_context].sum()),
            "right_no_context_zh": int(right[~has_context & ~is_tatoeba].sum()),
            "best_at_m0": {"w": best_m0[0], "right": table[best_m0]},
            "lm_alone_top1": int(((lm_top == rank) & (rank >= 0)).sum()),
            "mean_logprob_intended": float(np.nanmean(intended)),
            "grid": {f"w={w} m={m}": count for (w, m), count in table.items()}}
        print(f"start {start}: best w={best[0]} m={best[1]} right {table[best]}/{len(cases)}; "
              f"lm alone {results['starts'][str(start)]['lm_alone_top1']}; engine {results['engine_right']}", flush=True)
    order = sorted(STARTS, key=lambda s: (-results["starts"][str(s)]["right"], STARTS.index(s)))
    results["chosen"] = order[0]
    results["rule"] = "most right top-1 cases after tuning w and m on the slice; a tie goes to the order 151849, 151643, 2"
    folder = BENCH / "start-token"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{NAME}.json").write_text(json.dumps(results, indent=1) + "\n", encoding="utf-8")
    return results


def main():
    spec = load_spec(NAME)
    out = BENCH / "tokens"
    out.mkdir(parents=True, exist_ok=True)
    steps = sys.argv[1:] or ["load", "ids", "start"]
    if "load" in steps:
        check_load(spec, out)
    if "ids" in steps:
        check_ids(spec, out)
    if "start" in steps:
        result = start_token(spec, out)
        print("chosen start token:", result["chosen"])


if __name__ == "__main__":
    main()
