"""Scores the candidate lists with one model through zh_score and caches the answers.

For each set the script reads build/zh-lm/bench/lists/SET.jsonl, finds the cases that are not yet
in build/zh-lm/bench/scores/NAME/SET.jsonl, and sends each unique (context, candidates) request
once to zh_score (12 threads unless --threads N is given, cores 0-15, nice 10). It appends one line per case to the cache:
    id, candidates (as scored), lm_logprobs (natural log), lm_tokens (tokens per candidate)
A case without readings gets empty lists and no request. The cache is written as the answers
come, so a stopped run goes on where it stopped when started again.

Usage, from PowerShell:
    wsl.exe -d Ubuntu -- bash /mnt/d/Github/iphone-duo-keyboard/build/worktrees/zh-lm/scripts/zh-lm/bench/score.sh [--threads N] NAME SET...
--threads N sets the zh_score thread count (1 to 12); without it the count is 12, as in phase 2.
"""
import json
import sys
import time

from bench_common import BENCH, Request, ZhScore, load_spec, parse_answer, read_jsonl, read_list

THREADS = 12


def score_set(name: str, spec: dict, request: Request, set_name: str, threads: int) -> None:
    folder = BENCH / "scores" / name
    folder.mkdir(parents=True, exist_ok=True)
    cache = folder / f"{set_name}.jsonl"
    done = {}
    if cache.exists():
        for row in read_jsonl(cache):
            done[row["id"]] = row
    cases = read_list(set_name)
    for case in cases:
        if case["id"] in done and done[case["id"]]["candidates"] != case["candidates"]:
            raise SystemExit(f"{cache}: the cached candidates of {case['id']} differ from the list; delete the cache")
    todo = [case for case in cases if case["id"] not in done]
    print(f"{name} {set_name}: {len(cases)} cases, {len(done)} cached, {len(todo)} to score", flush=True)
    if not todo:
        return
    with open(cache, "a", encoding="utf-8", newline="\n") as file:
        for case in [case for case in todo if not case["candidates"]]:
            file.write(json.dumps({"id": case["id"], "candidates": [], "lm_logprobs": [], "lm_tokens": []},
                                  ensure_ascii=False) + "\n")
        groups = {}
        for case in todo:
            if case["candidates"]:
                groups.setdefault((case["context"], tuple(case["candidates"])), []).append(case)
        keys = list(groups)
        lines = [request.line(context, list(candidates)) for context, candidates in keys]
        process = ZhScore(spec["gguf"], threads, request.mode_arguments(), folder / f"{set_name}.zh_score.err")
        if request.adapter is None and int(process.ready["start"]) != spec["start_token_id"]:
            raise SystemExit(f"zh_score starts with token {process.ready['start']}, spec.json says {spec['start_token_id']}")
        started = time.time()
        for index, ((context, candidates), answer) in enumerate(zip(keys, process.run(lines))):
            logprobs, tokens = parse_answer(answer, len(candidates))
            for case in groups[(context, candidates)]:
                file.write(json.dumps({"id": case["id"], "candidates": case["candidates"], "lm_logprobs": logprobs,
                                       "lm_tokens": tokens}, ensure_ascii=False) + "\n")
            if (index + 1) % 1000 == 0:
                file.flush()
                rate = (index + 1) / (time.time() - started)
                print(f"  {index + 1}/{len(keys)} requests, {rate:.1f} per second", flush=True)
    print(f"{name} {set_name}: {len(keys)} requests in {time.time() - started:.0f} s", flush=True)


def main():
    arguments = sys.argv[1:]
    threads = THREADS
    if arguments and arguments[0] == "--threads":
        if len(arguments) < 2 or not arguments[1].isdigit() or not 1 <= int(arguments[1]) <= 12:
            raise SystemExit("--threads needs a whole number from 1 to 12")
        threads = int(arguments[1])
        arguments = arguments[2:]
    if len(arguments) < 2:
        raise SystemExit("usage: score.py [--threads N] MODEL_NAME SET...")
    name = arguments[0]
    print(f"zh_score threads: {threads}", flush=True)
    spec = load_spec(name)
    request = Request(spec)
    for set_name in arguments[1:]:
        score_set(name, spec, request, set_name, threads)


if __name__ == "__main__":
    main()
