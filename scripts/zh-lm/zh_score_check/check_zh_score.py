"""Checks build/zh-lm/tools/zh_score with a model file.

The checks:
 1. Text mode: every candidate gets a finite, negative log probability and a token count from 1
    to 128, and the three candidates after "我明天要去" get three different values.
 2. "tokens" mode: each token line has one field per candidate plus the context field. The field
    of each candidate holds as many ids as the answer line says. The context field starts with
    the start token and holds at most 129 ids. A context of more than 128 tokens gives 129 ids.
 3. "ids" mode on the token lines of check 2 gives answer lines that are byte for byte the same
    as the answer lines of text mode.
 4. Many long candidates, which need several batches, get the same values as the same
    candidates scored one per request, to 1e-3.
 5. Bad token lines stop the program with exit code 1: an id outside the vocabulary, a context
    of 130 ids, and a field that is not a list of numbers.

Usage, from the worktree root in WSL:
    taskset -c 0-23 nice -n 10 python3 scripts/zh-lm/zh_score_check/check_zh_score.py MODEL.gguf THREADS
Outputs: build/zh-lm/tools/zh_score_check/, the requests, the answers of each mode, the error
streams and summary.json. The script stops with an error when a check fails.
"""
import json
import math
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
SCORER = ROOT / "build" / "zh-lm" / "tools" / "zh_score"
OUTPUT = ROOT / "build" / "zh-lm" / "tools" / "zh_score_check"

LONG_CONTEXT = "我们今天早上一起去公园散步，看到很多人在跑步和打太极拳。" * 6
SENTENCE = "这是一个用来检查分批计算的很长的候选句子，里面有很多不同的汉字和标点符号。"
REQUESTS = [
    ["我明天要去", "北京", "背景", "被禁"],
    ["", "你好", "拟好", "你号"],
    ["我在用 PyTorch 训练", "模型", "魔性", "末行"],
    ["他说  你好", "吗", "嘛", "马"],
    [LONG_CONTEXT, "很开心", "很开薪"],
    ["今天天气", "很好", "恨好", "很号", "很高", "狠好", "很嚎", "哼好", "很毫"],
]
# 40 candidates of about 100 tokens each, more than one batch of 2048 tokens holds.
MANY = ["我想说", *[f"{index}号：" + SENTENCE * 2 for index in range(40)]]


def run(model: str, threads: str, mode: list[str], lines: list[str], name: str, expect_ok: bool = True):
    completed = subprocess.run([str(SCORER), model, threads, *mode], input="".join(line + "\n" for line in lines),
                               capture_output=True, text=True, encoding="utf-8")
    (OUTPUT / f"{name}.out").write_text(completed.stdout, encoding="utf-8", newline="\n")
    (OUTPUT / f"{name}.err").write_text(completed.stderr, encoding="utf-8", newline="\n")
    if expect_ok and completed.returncode != 0:
        raise SystemExit(f"{name}: exit code {completed.returncode}\n{completed.stderr}")
    return completed


def answers(stdout: str) -> list[list[tuple[float, int]]]:
    lines = stdout.splitlines()
    if not lines[0].startswith("ready "):
        raise SystemExit(f"the first line is not the ready line: {lines[0]!r}")
    parsed = []
    for line in lines[1:]:
        row = []
        for field in line.split("\t"):
            value, count = field.split(" ")
            row.append((float(value), int(count)))
        parsed.append(row)
    return parsed


def check(condition: bool, message: str, failures: list[str]):
    print(("ok    " if condition else "FAIL  ") + message)
    if not condition:
        failures.append(message)


def main():
    model, threads = sys.argv[1], sys.argv[2]
    if int(threads) > 8:
        raise SystemExit("use at most 8 threads")
    OUTPUT.mkdir(parents=True, exist_ok=True)
    request_lines = ["\t".join(request) for request in REQUESTS]
    (OUTPUT / "requests.tsv").write_text("".join(line + "\n" for line in request_lines), encoding="utf-8", newline="\n")
    failures: list[str] = []
    summary: dict = {"model": model, "threads": int(threads)}

    text = run(model, threads, [], request_lines, "text")
    text_answers = answers(text.stdout)
    summary["text_answers"] = [
        {"context": request[0][:40], "candidates": {c: {"log_probability": v, "tokens": n} for c, (v, n) in zip(request[1:], row)}}
        for request, row in zip(REQUESTS, text_answers)]
    summary["text_error_stream"] = text.stderr.splitlines()
    for request, row in zip(REQUESTS, text_answers):
        check(len(row) == len(request) - 1, f"text: {len(row)} answers for {len(request) - 1} candidates of {request[0][:12]!r}", failures)
        check(all(math.isfinite(v) and v < 0 and 1 <= n <= 128 for v, n in row),
              f"text: finite negative values and token counts 1..128 for {request[0][:12]!r}: {row}", failures)
    first = [value for value, _ in text_answers[0]]
    check(len(set(first)) == 3, f"text: 北京 背景 被禁 get three different values {first}", failures)

    tokens = run(model, threads, ["tokens"], request_lines, "tokens")
    token_lines = tokens.stdout.splitlines()[1:]
    start = int(tokens.stdout.splitlines()[0].split("start=")[1].split(" ")[0])
    for request, line, row in zip(REQUESTS, token_lines, text_answers):
        fields = line.split("\t")
        context_ids = fields[0].split(" ")
        check(len(fields) == len(request), f"tokens: {len(fields)} fields for {request[0][:12]!r}", failures)
        check(int(context_ids[0]) == start and len(context_ids) <= 129,
              f"tokens: the context field starts with the start token {start} and holds {len(context_ids)} ids", failures)
        check([len(field.split(" ")) for field in fields[1:]] == [n for _, n in row],
              f"tokens: candidate id counts equal the token counts of text mode for {request[0][:12]!r}", failures)
    long_context = token_lines[4].split("\t")[0].split(" ")
    check(len(long_context) == 129, f"tokens: the long context keeps the start token and its last 128 tokens ({len(long_context)} ids)", failures)
    summary["token_lines"] = token_lines

    ids = run(model, threads, ["ids"], token_lines, "ids")
    check(ids.stdout == text.stdout, "ids: the answer lines are byte for byte those of text mode", failures)
    summary["ids_error_stream"] = ids.stderr.splitlines()

    many = run(model, threads, [], ["\t".join(MANY)], "many")
    many_row = answers(many.stdout)[0]
    singles = run(model, threads, [], [f"{MANY[0]}\t{candidate}" for candidate in MANY[1:]], "singles")
    single_rows = [row[0] for row in answers(singles.stdout)]
    total_tokens = sum(n for _, n in many_row)
    largest = max(abs(a[0] - b[0]) for a, b in zip(many_row, single_rows))
    check(total_tokens > 2048, f"many: the 40 candidates hold {total_tokens} tokens, more than one batch", failures)
    check(largest < 1e-3, f"many: the largest difference to one candidate per request is {largest:.2e}", failures)
    summary["many"] = {"candidate_tokens": total_tokens, "largest_difference": largest}

    first_ids = token_lines[0].split("\t")
    vocabulary = int(tokens.stdout.splitlines()[0].split("vocabulary=")[1].split(" ")[0])
    bad = {
        "bad-id": f"{first_ids[0]}\t{vocabulary}",
        "bad-long-context": " ".join([str(start)] * 130) + f"\t{first_ids[1]}",
        "bad-field": f"{first_ids[0]}\t12 x3",
    }
    for name, line in bad.items():
        completed = run(model, threads, ["ids"], [line], name, expect_ok=False)
        message = completed.stderr.strip().splitlines()[-1] if completed.stderr.strip() else ""
        check(completed.returncode == 1, f"ids: {name} stops with exit code 1 ({message})", failures)

    summary["failures"] = failures
    (OUTPUT / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8", newline="\n")
    if failures:
        raise SystemExit(f"FAILED: {len(failures)} checks")
    print("all checks passed")


if __name__ == "__main__":
    main()
