"""Exports a finished train_zh.py run as a benchmark model folder build/zh-lm/models/NAME/.

GPT-2 runs (gpt2-zh-21k, wenzhong2-gpt2-110m), in WSL with the converter venv:
 1. HF folder build/zh-lm/models/NAME/hf: the run's merged weights (RUN/hf/model.safetensors), the
    base model's config.json and its tokenizer files (every base file except the weights, the
    config and README.md). The script checks that the run's config has the base architecture and
    that the weight names and shapes equal the base weights (less the attn.bias and
    attn.masked_bias mask buffers).
 2. model.Q4_K_M.gguf with the SAME path as the base model (prepare_model.py): the converter copy
    that models.json names for the base (build/zh-lm/convert/patched-*/convert_hf_to_gguf.py,
    llama.cpp b4846) --outtype f16, then llama-quantize Q4_K_M. The f16 file is deleted.
    llama-quantize gets 8 threads (the base used 12; the thread count does not change the result).
 3. spec.json: the base spec with this model's name, files, sha256 and a note on the run.
 4. Check: the first 50 unique (context, candidates) requests of zh-context.dev in file order, as
    lines of bench_common.Request. zh_score (ids mode, 8 threads) scores the GGUF, and the HF
    weights in float32 PyTorch score the SAME ids. The gap of a candidate is |GGUF - PyTorch|.
    The script measures the gap of the base model (its GGUF and its HF weights) once and keeps
    it in build/zh-lm/finetune/export/base-gap-BASE.json. The check passes when the largest gap
    of the fine-tuned model is at most the largest gap of the base model. The result goes to
    build/zh-lm/models/NAME/check.json; the script exits 1 when the check fails.

vimeml-tiny-zh-v1 runs, in Windows with the venv of the worktree lm-domain:
 1. build/zh-lm/models/NAME/weights.pt and config.json, in the format vimeml_model.load_model
    reads (strict names, the weight count of the release).
 2. spec.json: the base spec with weights_dir = this folder and the new weights_sha256, so
    vimeml_score.py NAME and vimeml_bpc.py NAME run the model unchanged.
 3. Check: load_model with the sha256, and the 50 requests above scored with
    vimeml_model.score_requests (the bench path, CPU float32): every value must be finite, and the
    mean change against the base model goes to check.json.

Run every export inside the CPU lock (8 threads), for example:
    wsl.exe -d Ubuntu -- python3 /mnt/d/Github/iphone-duo-keyboard/build/worktrees/zh-lm/scripts/zh-lm/finetune/cpu_lock.py run --label export-NAME --threads 8 -- \\
        /root/venvs/zh-lm-convert/bin/python -I /mnt/d/.../scripts/zh-lm/finetune/export.py --run /mnt/d/.../build/zh-lm/finetune/runs/RUN --name NAME
    & D:\\...\\lm-domain\\build\\lm-domain\\venv\\Scripts\\python.exe D:\\...\\scripts\\zh-lm\\finetune\\cpu_lock.py run --label export-NAME --threads 8 -- `
        D:\\...\\lm-domain\\build\\lm-domain\\venv\\Scripts\\python.exe -I D:\\...\\scripts\\zh-lm\\finetune\\export.py --run D:\\...\\runs\\RUN --name NAME
"""
import argparse
import json
import math
import os
import shutil
import struct
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
BENCH_SCRIPTS = ROOT / "scripts" / "zh-lm" / "bench"
sys.path.insert(0, str(BENCH_SCRIPTS))
sys.path.insert(0, str(BENCH_SCRIPTS / "vimeml"))
from bench_common import MODELS, Request, ZhScore, load_spec, parse_answer, read_list  # noqa: E402

REGISTRY = BENCH_SCRIPTS / "models.json"
QUANTIZE = ROOT / "build" / "zh-lm" / "llama-b4846" / "bin" / "llama-quantize"
EXPORT = ROOT / "build" / "zh-lm" / "finetune" / "export"
CHECK_SET = "zh-context.dev"
CHECK_REQUESTS = 50
GPT2_BASES = ("gpt2-zh-21k", "wenzhong2-gpt2-110m")
VIMEML_BASE = "vimeml-tiny-zh-v1"
ARCHITECTURE_KEYS = ("model_type", "n_embd", "n_layer", "n_head", "n_positions", "n_ctx", "vocab_size",
                     "layer_norm_epsilon", "activation_function", "n_inner")


def threads() -> int:
    if "CPU_LOCK_THREADS" not in os.environ:
        raise SystemExit("CPU_LOCK_THREADS is not set: run export.py inside cpu_lock.py run --threads N")
    value = int(os.environ["CPU_LOCK_THREADS"])
    if not 1 <= value <= 8:
        raise SystemExit(f"CPU_LOCK_THREADS={value}; the machine rule allows 1 to 8")
    return value


def sha256(path: Path) -> str:
    import hashlib
    digest = hashlib.sha256()
    with open(path, "rb") as file:
        for block in iter(lambda: file.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def safetensors_header(path: Path) -> dict:
    with open(path, "rb") as file:
        length = struct.unpack("<Q", file.read(8))[0]
        header = json.loads(file.read(length))
    header.pop("__metadata__", None)
    return header


def check_requests() -> list[tuple[str, list[str]]]:
    requests, seen = [], set()
    for case in read_list(CHECK_SET):
        key = (case["context"], tuple(case["candidates"]))
        if case["candidates"] and key not in seen:
            seen.add(key)
            requests.append((case["context"], list(case["candidates"])))
        if len(requests) == CHECK_REQUESTS:
            return requests
    raise SystemExit(f"{CHECK_SET} has fewer than {CHECK_REQUESTS} unique requests")


def gap_summary(gaps: list[float]) -> dict:
    ordered = sorted(gaps)
    return {"candidates": len(gaps), "mean_abs": sum(gaps) / len(gaps),
            "p95_abs": ordered[min(len(ordered) - 1, math.ceil(0.95 * len(ordered)) - 1)], "max_abs": ordered[-1]}


# ---- GPT-2 --------------------------------------------------------------------------------------

def pytorch_logprobs(hf_dir: Path, lines: list[str]) -> list[list[float]]:
    """float32 PyTorch scores of zh_score ids-mode lines: start + context ids, then each candidate's ids."""
    import torch
    from transformers import AutoModelForCausalLM
    torch.set_num_threads(threads())
    model = AutoModelForCausalLM.from_pretrained(hf_dir, local_files_only=True, trust_remote_code=False,
                                                 use_safetensors=True, torch_dtype=torch.float32)
    model.eval()
    out = []
    with torch.no_grad():
        for line in lines:
            fields = [list(map(int, field.split())) for field in line.split("\t")]
            prefix, candidates = fields[0], fields[1:]
            rows = [prefix + ids for ids in candidates]
            width = max(len(row) for row in rows)
            inputs = torch.zeros((len(rows), width), dtype=torch.long)
            for place, row in enumerate(rows):
                inputs[place, :len(row)] = torch.tensor(row)
            logits = model(input_ids=inputs).logits.float().log_softmax(-1)
            values = []
            for place, ids in enumerate(candidates):
                begin = len(prefix)
                positions = torch.arange(begin - 1, begin - 1 + len(ids))
                values.append(float(logits[place, positions, torch.tensor(ids)].double().sum()))
            out.append(values)
    return out


def zh_score_logprobs(spec: dict, lines: list[str], request: Request, error_log: Path) -> list[list[float]]:
    # cpu_lock.py run already pins the process to cores 0-15 at nice 10, so no second pin here.
    process = ZhScore(spec["gguf"], threads(), request.mode_arguments(), error_log, pin=[])
    return [parse_answer(answer, len(line.split("\t")) - 1)[0] for line, answer in zip(lines, process.run(lines))]


def measure_gap(spec: dict, hf_dir: Path, label: str) -> dict:
    request = Request(spec)
    requests = check_requests()
    lines = [request.line(context, candidates) for context, candidates in requests]
    EXPORT.mkdir(parents=True, exist_ok=True)
    gguf_values = zh_score_logprobs(spec, lines, request, EXPORT / f"{label}.zh_score.err")
    torch_values = pytorch_logprobs(hf_dir, lines)
    gaps, agree = [], 0
    for gguf_row, torch_row in zip(gguf_values, torch_values):
        for a, b in zip(gguf_row, torch_row):
            if not (math.isfinite(a) and math.isfinite(b)):
                raise SystemExit(f"{label}: a non-finite score (GGUF {a}, PyTorch {b})")
            gaps.append(abs(a - b))
        agree += max(range(len(gguf_row)), key=gguf_row.__getitem__) == max(range(len(torch_row)), key=torch_row.__getitem__)
    return {"gguf": spec["gguf"], "hf_dir": str(hf_dir), "requests": len(lines), "set": CHECK_SET,
            "gap": gap_summary(gaps), "same_best_candidate": agree,
            "mean_logprob_gguf": sum(map(sum, gguf_values)) / len(gaps),
            "mean_logprob_pytorch": sum(map(sum, torch_values)) / len(gaps)}


def export_gpt2(run: Path, weights: Path, result: dict, name: str) -> None:
    base = result["model"]
    base_spec = load_spec(base)
    entry = json.loads(REGISTRY.read_text(encoding="utf-8"))[base]
    converter = ROOT / entry["converter"]
    base_hf = Path(base_spec["hf_local_dir"])
    folder = MODELS / name
    hf = folder / "hf"
    if folder.exists():
        raise SystemExit(f"{folder} already exists; delete it or choose another name")

    # 1. The HF folder.
    trained = weights / "hf"
    run_config = json.loads((trained / "config.json").read_text(encoding="utf-8"))
    base_config = json.loads((base_hf / "config.json").read_text(encoding="utf-8"))
    for key in ARCHITECTURE_KEYS:
        if run_config.get(key) != base_config.get(key):
            raise SystemExit(f"config {key}: the run has {run_config.get(key)!r}, the base {base_config.get(key)!r}")
    # The base file also holds the attention mask buffers, which the converter skips and transformers no longer saves.
    base_header = {k: v for k, v in safetensors_header(base_hf / "model.safetensors").items()
                   if not k.endswith((".attn.bias", ".attn.masked_bias"))}
    run_header = safetensors_header(trained / "model.safetensors")
    if set(run_header) != set(base_header):
        raise SystemExit(f"weight names differ: missing {sorted(set(base_header) - set(run_header))}, "
                         f"extra {sorted(set(run_header) - set(base_header))}")
    for key, value in base_header.items():
        if run_header[key]["shape"] != value["shape"] or run_header[key]["dtype"] != "F32":
            raise SystemExit(f"{key}: the run has {run_header[key]}, the base {value}")
    hf.mkdir(parents=True)
    shutil.copyfile(trained / "model.safetensors", hf / "model.safetensors")
    for path in sorted(base_hf.iterdir()):
        if path.name not in ("model.safetensors", "README.md"):
            shutil.copyfile(path, hf / path.name)  # config.json and the tokenizer files of the base
    copied = sorted(path.name for path in hf.iterdir())
    print(f"HF folder {hf}: {copied}", flush=True)

    # 2. The GGUF, as prepare_model.py made the base.
    f16 = folder / "model.f16.gguf"
    target = folder / "model.Q4_K_M.gguf"
    subprocess.run([sys.executable, "-I", str(converter), str(hf), "--outtype", "f16", "--outfile", str(f16)], check=True)
    subprocess.run([str(QUANTIZE), str(f16), str(target), "Q4_K_M", str(threads())], check=True)
    f16.unlink()

    # 3. spec.json.
    params = sum(math.prod(entry_["shape"]) for entry_ in run_header.values())
    spec = {key: base_spec[key] for key in ("tokenizer_mode", "start_token_id", "tokenizer", "license")}
    spec.update({
        "name": name, "hf_repo": None, "revision": None,
        "base_model": base, "base_hf_repo": base_spec["hf_repo"], "base_revision": base_spec["revision"],
        "hf_local_dir": str(hf), "params": params,
        "notes": (f"Fine-tune of {base} by scripts/zh-lm/finetune/train_zh.py ({result['method']}, model of step {result['chosen_step']} of {result['steps']} steps, "
                  f"seed {result['arguments']['seed']}; run folder {run}). Same tokenizer adapter, start token and "
                  f"converter as the base. params counts the safetensors weights, without the attn.bias masks that the "
                  f"base file also holds (attn.bias, attn.masked_bias). Base notes: {base_spec['notes']}"),
        "made_from": f"{converter.relative_to(ROOT).as_posix()} (llama.cpp b4846 copy) --outtype f16, then llama-quantize Q4_K_M {threads()}",
        "gguf_bytes": target.stat().st_size, "gguf_sha256": sha256(target),
        "train_result": {key: result[key] for key in ("method", "steps", "chosen_step", "w0", "m0", "train_lists", "train_lists_with_intended")},
    })
    (folder / "spec.json").write_text(json.dumps(spec, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {folder / 'spec.json'}", flush=True)

    # 4. The check.
    base_gap_path = EXPORT / f"base-gap-{base}.json"
    if base_gap_path.exists():
        base_gap = json.loads(base_gap_path.read_text(encoding="utf-8"))
    else:
        base_gap = measure_gap(base_spec, base_hf, f"base-{base}")
        base_gap_path.write_text(json.dumps(base_gap, indent=1) + "\n", encoding="utf-8")
    tuned_gap = measure_gap(load_spec(name), hf, name)
    passed = tuned_gap["gap"]["max_abs"] <= base_gap["gap"]["max_abs"]
    check = {"rule": "pass when the largest |GGUF - PyTorch float32| candidate gap of the fine-tuned model is at most "
                     "the largest gap of the base model, on the same 50 requests",
             "passed": passed, "base": base_gap, "fine_tuned": tuned_gap}
    (folder / "check.json").write_text(json.dumps(check, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(check, indent=1), flush=True)
    if not passed:
        raise SystemExit(1)


# ---- vimeml -------------------------------------------------------------------------------------

def export_vimeml(run: Path, weights: Path, result: dict, name: str) -> None:
    import torch
    import vimeml_model
    torch.set_num_threads(threads())
    base = result["model"]
    base_spec = vimeml_model.load_spec_pytorch(base)
    folder = MODELS / name
    if folder.exists():
        raise SystemExit(f"{folder} already exists; delete it or choose another name")
    folder.mkdir(parents=True)
    shutil.copyfile(weights / "vimeml" / "weights.pt", folder / "weights.pt")
    shutil.copyfile(weights / "vimeml" / "config.json", folder / "config.json")
    digest = sha256(folder / "weights.pt")
    model = vimeml_model.load_model(folder, digest)
    spec = dict(base_spec)
    spec.update({
        "name": name, "hf_repo": None, "revision": None, "base_model": base,
        "base_hf_repo": base_spec["hf_repo"], "base_revision": base_spec["revision"],
        "weights_dir": vimeml_model_wsl_path(folder), "weights_sha256": digest,
        "notes": (f"Fine-tune of {base} by scripts/zh-lm/finetune/train_zh.py (full, model of step {result['chosen_step']} of {result['steps']} steps, seed "
                  f"{result['arguments']['seed']}; run folder {run}). weights.pt and config.json are in this folder; the "
                  f"tokenizer and the license files stay in the base snapshot (hf_local_dir). Base notes: {base_spec['notes']}"),
        "made_from": f"{weights / 'vimeml' / 'weights.pt'} (FP32 state dict of vimeml_model.TinyGPT), copied",
        "train_result": {key: result[key] for key in ("method", "steps", "chosen_step", "w0", "m0", "train_lists", "train_lists_with_intended")},
    })
    (folder / "spec.json").write_text(json.dumps(spec, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {folder / 'spec.json'}", flush=True)

    tokenizer = vimeml_model.Tokenizer(Path(vimeml_model.windows_path(spec["tokenizer"].partition(":")[2])))
    requests = check_requests()
    base_model = vimeml_model.load_model(Path(vimeml_model.windows_path(base_spec["weights_dir"])), base_spec["weights_sha256"])
    tuned = vimeml_model.score_requests(model, tokenizer, requests, spec["start_token_id"], "cpu")
    before = vimeml_model.score_requests(base_model, tokenizer, requests, spec["start_token_id"], "cpu")
    changes = [abs(a - b) for (row_a, *_), (row_b, *_) in zip(tuned, before) for a, b in zip(row_a, row_b)]
    check = {"rule": "load_model with the sha256 (strict names, weight count), and finite scores of the 50 requests",
             "passed": True, "requests": len(requests), "set": CHECK_SET,
             "mean_logprob_fine_tuned": sum(sum(row) for row, *_ in tuned) / len(changes),
             "mean_logprob_base": sum(sum(row) for row, *_ in before) / len(changes),
             "mean_abs_change_against_base": sum(changes) / len(changes)}
    (folder / "check.json").write_text(json.dumps(check, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(check, indent=1), flush=True)


def vimeml_model_wsl_path(path: Path) -> str:
    text = str(path.absolute())
    return "/mnt/" + text[0].lower() + text[2:].replace("\\", "/")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--run", type=Path, required=True, help="the --out folder of a finished train_zh.py run")
    parser.add_argument("--name", required=True, help="the new model folder name under build/zh-lm/models")
    parser.add_argument("--best", action="store_true", help="export RUN/best (train_zh.py --keep-best) instead of the last step")
    arguments = parser.parse_args()
    result = json.loads((arguments.run / "train-result.json").read_text(encoding="utf-8"))
    if arguments.best:
        weights = arguments.run / "best"
        result["chosen_step"] = json.loads((weights / "best.json").read_text(encoding="utf-8"))["step"]
        if result.get("best_step") != result["chosen_step"]:
            raise SystemExit(f"{weights / 'best.json'} has step {result['chosen_step']}, train-result.json best_step {result.get('best_step')}")
    else:
        weights, result["chosen_step"] = arguments.run, result["steps"]
    if result["model"] in GPT2_BASES:
        if not sys.platform.startswith("linux"):
            raise SystemExit("a GPT-2 export runs in WSL with the converter venv")
        export_gpt2(arguments.run, weights, result, arguments.name)
    elif result["model"] == VIMEML_BASE:
        if sys.platform != "win32":
            raise SystemExit("a vimeml export runs in Windows with the venv of the worktree lm-domain")
        export_vimeml(arguments.run, weights, result, arguments.name)
    else:
        raise SystemExit(f"unknown base model {result['model']}")


if __name__ == "__main__":
    main()
