"""Compares the keyboard's scorer in its token-id mode with the benchmark's zh_score answers.

The script takes every STEP-th case of zh-context.dev and tatoeba.dev in file order (twin cases
with the same context stay next to each other, so the cache of DUO_LM_REUSE_PREFIX gets reused),
writes the token lines that the benchmark sent to zh_score (bench_common.Request.line), and runs
build/zh-lm/tools/scorer_ids_cli with "prefix" and "check". It compares each log probability with
the cached zh_score answer of build/zh-lm/bench/scores/MODEL/SET.jsonl, and the reading that the
re-ranking rule picks with both sets of numbers (rule of evaluate.py, w and m from the model's
result json). It writes build/zh-lm/keyboard/compare_scorer.json.

Usage, in WSL (cpu_lock.py sets 2 threads):
  python3 scripts/zh-lm/finetune/cpu_lock.py run --label compare-scorer --threads 2 -- \
    python3 scripts/zh-lm/keyboard/compare_scorer.py wenzhong2-gpt2-110m-ft STEP
"""
import json
import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bench"))
from bench_common import BENCH, PIN, ROOT, Request, load_spec, read_jsonl, read_list  # noqa: E402

CLI = ROOT / "build" / "zh-lm" / "tools" / "scorer_ids_cli"
OUT = ROOT / "build" / "zh-lm" / "keyboard" / "compare_scorer.json"
SETS = ["zh-context.dev", "tatoeba.dev"]


def choose(engine: list[float], lm: list[float], w: float, m: float) -> int:
    combined = [e + w * l for e, l in zip(engine, lm)]
    best = max(range(len(combined)), key=lambda index: (combined[index], -index))
    return best if combined[best] > combined[0] + m else 0


def main():
    if len(sys.argv) != 3:
        raise SystemExit("usage: compare_scorer.py MODEL STEP")
    name, step = sys.argv[1], int(sys.argv[2])
    spec = load_spec(name)
    request = Request(spec)
    result = json.loads((BENCH / "results" / f"{name}.json").read_text(encoding="utf-8"))
    w, m = result["setting"]["w"], result["setting"]["m"]
    cases, cached = [], {}
    for set_name in SETS:
        cases += [case for case in read_list(set_name)[::step] if case["candidates"]]
        for row in read_jsonl(BENCH / "scores" / name / f"{set_name}.jsonl"):
            cached[row["id"]] = row
    lines = "".join(request.line(case["context"], case["candidates"]) + "\n" for case in cases)
    threads = os.environ.get("CPU_LOCK_THREADS", "2")
    completed = subprocess.run(
        [*PIN, str(CLI), spec["gguf"], threads, str(spec["start_token_id"]), "prefix", "check"],
        input=lines, capture_output=True, text=True, encoding="utf-8")
    if completed.returncode != 0:
        raise SystemExit(f"scorer_ids_cli failed: {completed.stderr.strip()}")
    answers = completed.stdout.splitlines()
    if not answers[0].startswith("ready ") or len(answers) - 1 != len(cases):
        raise SystemExit(f"scorer_ids_cli gave {len(answers) - 1} answers for {len(cases)} cases")
    widest, numbers, same_choice, differ = 0.0, 0, 0, []
    for case, answer in zip(cases, answers[1:]):
        mine = [float(part.split(" ")[0]) for part in answer.split("\t")]
        theirs = cached[case["id"]]["lm_logprobs"]
        if cached[case["id"]]["candidates"] != case["candidates"] or len(mine) != len(theirs):
            raise SystemExit(f"{case['id']}: the cached answer does not match the list")
        for a, b in zip(mine, theirs):
            widest = max(widest, abs(a - b))
            numbers += 1
        mine_choice = choose(case["engine_scores"], mine, w, m)
        their_choice = choose(case["engine_scores"], theirs, w, m)
        if mine_choice == their_choice:
            same_choice += 1
        else:
            differ.append({"id": case["id"], "keyboard": mine_choice, "zh_score": their_choice})
    summary = {
        "model": name, "step": step, "sets": SETS, "cases": len(cases), "numbers": numbers,
        "widest_difference": widest, "w": w, "m": m, "same_choice": same_choice, "different_choice": differ,
        "scorer_info": completed.stderr.strip().splitlines()[-1],
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(summary, indent=1, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({key: value for key, value in summary.items() if key != "different_choice"}, ensure_ascii=False))
    print(f"{len(differ)} cases with another choice")


if __name__ == "__main__":
    main()
