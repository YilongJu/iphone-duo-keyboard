"""Measures the speed of one model in zh_score on keyboard-like requests.

Requests: 500 cases of zh-context.dev with 8 readings, chosen by the order of the SHA-1 of the
case id, each with a different (context, readings) pair. The context is cut to its last 32
characters. Each request is one context and its 8 readings.

zh_score runs with 2 threads on cores 0-15 at nice 10. The script runs the 500 requests once to
warm the file cache and the processor, then once more for the measurement. It takes the median and
95th percentile ms per request (zh_score's own timer: one context and its 8 readings, from the
first model call to the answer), the highest RssAnon, and the tokens per request (start token,
context and the 8 readings, from zh_score's "tokens" mode or the ids-mode lines). It also reads the
Windows processor load before and after (Win32_Processor LoadPercentage), because other programs
share the machine. The ratio is against results/smollm2-135m.speed.json.

Usage, from PowerShell, while no other heavy job of ours runs:
    wsl.exe -d Ubuntu -- bash /mnt/d/Github/iphone-duo-keyboard/build/worktrees/zh-lm/scripts/zh-lm/bench/speed.sh NAME
Output: build/zh-lm/bench/results/NAME.speed.json
"""
import hashlib
import json
import re
import statistics
import subprocess
import sys
from pathlib import Path

from bench_common import BENCH, PIN, Request, ZhScore, load_spec, read_list

COUNT = 500
CONTEXT_CHARACTERS = 32
CANDIDATES = 8
THREADS = 2
REFERENCE = "smollm2-135m"
TIME_LINE = re.compile(r"(\d+) requests, median ([0-9.]+) ms, 95th percentile ([0-9.]+) ms per request")
RSS_LINE = re.compile(r"highest RssAnon (-?\d+) kB")


def windows_load() -> int | None:
    completed = subprocess.run(["powershell.exe", "-NoProfile", "-Command",
                                "(Get-CimInstance Win32_Processor | Measure-Object -Property LoadPercentage -Average).Average"],
                               capture_output=True, text=True)
    text = completed.stdout.strip()
    return int(float(text)) if completed.returncode == 0 and text else None


def requests() -> list[tuple[str, list[str]]]:
    cases = [case for case in read_list("zh-context.dev") if len(case["candidates"]) == CANDIDATES]
    cases.sort(key=lambda case: hashlib.sha1(case["id"].encode("utf-8")).hexdigest())
    chosen, seen = [], set()
    for case in cases:
        key = (case["context"][-CONTEXT_CHARACTERS:], tuple(case["candidates"]))
        if key not in seen:
            seen.add(key)
            chosen.append((key[0], list(key[1])))
        if len(chosen) == COUNT:
            return chosen
    raise SystemExit(f"only {len(chosen)} requests with {CANDIDATES} readings")


def main():
    if len(sys.argv) != 2:
        raise SystemExit("usage: speed.py NAME")
    name = sys.argv[1]
    spec = load_spec(name)
    request = Request(spec)
    chosen = requests()
    lines = [request.line(context, candidates) for context, candidates in chosen]
    out = BENCH / "results"
    out.mkdir(parents=True, exist_ok=True)
    logs = BENCH / "speed"
    logs.mkdir(parents=True, exist_ok=True)

    if request.adapter is None:
        process = ZhScore(spec["gguf"], 1, ["tokens"], logs / f"{name}.tokens.err")
        token_lines = list(process.run(lines))
    else:
        token_lines = lines
    tokens = [sum(len(field.split(" ")) for field in line.split("\t")) for line in token_lines]

    load_before = windows_load()
    for run in ("warm", "measured"):
        error_log = logs / f"{name}.{run}.err"
        process = ZhScore(spec["gguf"], THREADS, request.mode_arguments(), error_log)
        if request.adapter is None and int(process.ready["start"]) != spec["start_token_id"]:
            raise SystemExit(f"zh_score starts with {process.ready['start']}, spec.json says {spec['start_token_id']}")
        answers = list(process.run(lines))
    load_after = windows_load()
    if len(answers) != COUNT:
        raise SystemExit("zh_score gave too few answers")
    errors = Path(error_log).read_text(encoding="utf-8")
    timing = TIME_LINE.search(errors)
    rss = RSS_LINE.search(errors)
    if timing is None or rss is None or int(timing.group(1)) != COUNT:
        raise SystemExit(f"no timing lines in {error_log}")
    result = {
        "model": name, "requests": COUNT, "context_characters": CONTEXT_CHARACTERS, "candidates": CANDIDATES,
        "threads": THREADS, "pin": " ".join(PIN),
        "median_ms": float(timing.group(2)), "p95_ms": float(timing.group(3)),
        "tokens_per_request_mean": statistics.mean(tokens), "tokens_per_request_median": statistics.median(tokens),
        "peak_rss_anon_kb": int(rss.group(1)), "gguf_bytes": Path(spec["gguf"]).stat().st_size,
        "windows_load_percent_before": load_before, "windows_load_percent_after": load_after,
    }
    reference = out / f"{REFERENCE}.speed.json"
    if name == REFERENCE:
        result["ratio_to_smollm2_135m"] = {"median": 1.0, "p95": 1.0}
    elif reference.exists():
        base = json.loads(reference.read_text(encoding="utf-8"))
        result["ratio_to_smollm2_135m"] = {"median": result["median_ms"] / base["median_ms"],
                                           "p95": result["p95_ms"] / base["p95_ms"]}
    else:
        result["ratio_to_smollm2_135m"] = f"not measured: run speed.py {REFERENCE} first"
    (out / f"{name}.speed.json").write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=1))


if __name__ == "__main__":
    main()
