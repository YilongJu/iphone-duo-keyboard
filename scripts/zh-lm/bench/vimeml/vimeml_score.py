"""score.py for a PyTorch-runtime model (spec "runtime": "pytorch", today vimeml-tiny-zh-v1).

Writes build/zh-lm/bench/scores/NAME/SET.jsonl in the cache format of score.py, one line per case:
    id, candidates (as scored), lm_logprobs (natural log, 5 decimals), lm_tokens (ids per candidate)
so evaluate.py reads it unchanged. The run is resumable like score.py: cached cases are kept, and
each unique (context, candidates) request is scored once. The scoring rule is in vimeml_model.py.
Next to the cache, SET.pytorch.json records the run and how many requests had a cut context.

Usage, from PowerShell, with the Windows Python of the worktree lm-domain:
    $env:OMP_NUM_THREADS = "8"
    D:\\Github\\iphone-duo-keyboard\\build\\worktrees\\lm-domain\\build\\lm-domain\\venv\\Scripts\\python.exe -I `
        D:\\Github\\iphone-duo-keyboard\\build\\worktrees\\zh-lm\\scripts\\zh-lm\\bench\\vimeml\\vimeml_score.py NAME cpu|cuda SET...
cpu uses OMP_NUM_THREADS threads (1 to 8; the script stops when it is unset). cuda takes the shared GPU lock and caps GPU memory at 8 GB.
"""
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import torch  # noqa: E402

from bench_common import BENCH, read_jsonl, read_list  # noqa: E402
from vimeml_model import (Tokenizer, load_model, load_spec_pytorch, pin_process, score_requests,  # noqa: E402
                          windows_path)

GPU_LOCK_DIR = Path(r"D:\Github\iphone-duo-keyboard\build\worktrees\lm-domain\scripts\lm-finetune2")
GPU_LOCK_FILE = Path("D:/Github/iphone-duo-keyboard/build/gpu.lock")
GPU_MEMORY_BYTES = 8 * 1024 ** 3
REQUESTS_PER_STEP = 256


def score_set(name, spec, model, tokenizer, device, set_name):
    folder = BENCH / "scores" / name
    folder.mkdir(parents=True, exist_ok=True)
    cache = folder / f"{set_name}.jsonl"
    done = {row["id"]: row for row in read_jsonl(cache)} if cache.exists() else {}
    cases = read_list(set_name)
    for case in cases:
        if case["id"] in done and done[case["id"]]["candidates"] != case["candidates"]:
            raise SystemExit(f"{cache}: the cached candidates of {case['id']} differ from the list; delete the cache")
    todo = [case for case in cases if case["id"] not in done]
    print(f"{name} {set_name}: {len(cases)} cases, {len(done)} cached, {len(todo)} to score", flush=True)
    if not todo:
        return
    started = time.time()
    cut = 0
    with open(cache, "a", encoding="utf-8", newline="\n") as file:
        for case in [case for case in todo if not case["candidates"]]:
            file.write(json.dumps({"id": case["id"], "candidates": [], "lm_logprobs": [], "lm_tokens": []},
                                  ensure_ascii=False) + "\n")
        groups = {}
        for case in todo:
            if case["candidates"]:
                groups.setdefault((case["context"], tuple(case["candidates"])), []).append(case)
        keys = list(groups)
        for begin in range(0, len(keys), REQUESTS_PER_STEP):
            step = keys[begin:begin + REQUESTS_PER_STEP]
            answers = score_requests(model, tokenizer, [(c, list(k)) for c, k in step], spec["start_token_id"], device)
            for (context, candidates), (logprobs, tokens, keep, total) in zip(step, answers):
                cut += keep < total
                for case in groups[(context, candidates)]:
                    file.write(json.dumps({"id": case["id"], "candidates": case["candidates"],
                                           "lm_logprobs": [round(v, 5) for v in logprobs], "lm_tokens": tokens},
                                          ensure_ascii=False) + "\n")
            file.flush()
            done_count = begin + len(step)
            print(f"  {done_count}/{len(keys)} requests, {done_count / (time.time() - started):.1f} per second", flush=True)
    seconds = time.time() - started
    record = {"model": name, "set": set_name, "device": device, "threads": torch.get_num_threads(),
              "requests": len(keys), "requests_with_cut_context": cut, "seconds": seconds,
              "start_token_id": spec["start_token_id"], "rule": "vimeml_model.py"}
    (folder / f"{set_name}.pytorch.json").write_text(json.dumps(record, indent=1) + "\n", encoding="utf-8")
    print(f"{name} {set_name}: {len(keys)} requests in {seconds:.0f} s, {cut} with a cut context", flush=True)


def main():
    if len(sys.argv) < 4 or sys.argv[2] not in ("cpu", "cuda"):
        raise SystemExit("usage: vimeml_score.py NAME cpu|cuda SET...  (threads come from OMP_NUM_THREADS, 1 to 8)")
    name, device, sets = sys.argv[1], sys.argv[2], sys.argv[3:]
    threads = int(os.environ["OMP_NUM_THREADS"])
    if not 1 <= threads <= 8:
        raise SystemExit(f"OMP_NUM_THREADS={threads}: the machine rule allows 1 to 8 threads")
    pin_process()
    torch.set_num_threads(threads)
    spec = load_spec_pytorch(name)
    inference = Path(windows_path(spec["weights_dir"]))
    model = load_model(inference, spec["weights_sha256"])
    tokenizer = Tokenizer(Path(windows_path(spec["tokenizer"].partition(":")[2])))
    if device == "cuda":
        sys.path.insert(0, str(GPU_LOCK_DIR))
        import gpu_lock
        gpu_lock.NAME = "zh-lm bench (Claude agent, scores of vimeml-tiny-zh-v1)"
        with gpu_lock.GpuLock(GPU_LOCK_FILE, f"vimeml_score.py {name}"):
            torch.cuda.set_per_process_memory_fraction(GPU_MEMORY_BYTES / torch.cuda.get_device_properties(0).total_memory)
            torch.backends.cuda.matmul.allow_tf32 = False
            model.to("cuda")
            for set_name in sets:
                score_set(name, spec, model, tokenizer, "cuda", set_name)
            model.to("cpu")
            torch.cuda.empty_cache()
    else:
        for set_name in sets:
            score_set(name, spec, model, tokenizer, "cpu", set_name)


if __name__ == "__main__":
    main()
