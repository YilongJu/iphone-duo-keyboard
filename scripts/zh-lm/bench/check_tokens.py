"""Checks that zh_score cuts text into the same ids as the Hugging Face tokenizer of a text-mode model.

The script takes COUNT requests of zh-context.dev (the first COUNT unique contexts with a
non-empty context, in list order), runs zh_score in its "tokens" mode, and compares every field:
the first field must be start_token_id plus the last 128 ids of the context, and each candidate
field must be the ids of the candidate alone. The Hugging Face side is
AutoTokenizer(spec hf_local_dir).encode(text, add_special_tokens=False). The script writes
build/zh-lm/bench/tokens/NAME.json and stops with exit code 1 on any difference.

Usage, from PowerShell:
    wsl.exe -d Ubuntu -- bash /mnt/d/Github/iphone-duo-keyboard/build/worktrees/zh-lm/scripts/zh-lm/bench/check_tokens.sh NAME [COUNT]
"""
import json
import sys

from bench_common import BENCH, MAX_CONTEXT_IDS, ZhScore, load_spec, read_list


def main():
    name = sys.argv[1]
    count = int(sys.argv[2]) if len(sys.argv) > 2 else 200
    spec = load_spec(name)
    if spec["tokenizer_mode"] != "text" or spec["hf_local_dir"] is None:
        raise SystemExit("check_tokens.py is for text-mode models with Hugging Face files")
    from transformers import AutoTokenizer
    tokenizer = AutoTokenizer.from_pretrained(spec["hf_local_dir"], local_files_only=True, trust_remote_code=False)
    requests, seen = [], set()
    for case in read_list("zh-context.dev"):
        if case["context"] and case["candidates"] and case["context"] not in seen:
            seen.add(case["context"])
            requests.append(case)
        if len(requests) == count:
            break
    if len(requests) != count:
        raise SystemExit(f"only {len(requests)} requests found")
    out = BENCH / "tokens"
    out.mkdir(parents=True, exist_ok=True)
    process = ZhScore(spec["gguf"], 1, ["tokens"], out / f"{name}.zh_score.err")
    if int(process.ready["start"]) != spec["start_token_id"]:
        raise SystemExit(f"zh_score starts with {process.ready['start']}, spec.json says {spec['start_token_id']}")
    lines = ["\t".join([case["context"], *case["candidates"]]) for case in requests]
    differences, fields, texts = [], 0, 0
    for case, answer in zip(requests, process.run(lines)):
        got = [[int(value) for value in field.split(" ")] for field in answer.split("\t")]
        want = [[spec["start_token_id"], *tokenizer.encode(case["context"], add_special_tokens=False)[-MAX_CONTEXT_IDS:]]]
        want += [tokenizer.encode(candidate, add_special_tokens=False) for candidate in case["candidates"]]
        texts += 1
        for index, (a, b) in enumerate(zip(got, want)):
            fields += 1
            if a != b:
                differences.append({"id": case["id"], "field": index,
                                    "text": case["context"] if index == 0 else case["candidates"][index - 1],
                                    "zh_score": a, "hf": b})
        if len(got) != len(want):
            differences.append({"id": case["id"], "field_count": [len(got), len(want)]})
    result = {"model": name, "requests": texts, "fields_compared": fields, "differences": len(differences),
              "first_differences": differences[:20], "start_token_id": spec["start_token_id"],
              "hf_tokenizer": spec["hf_local_dir"]}
    (out / f"{name}.json").write_text(json.dumps(result, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"{name}: {texts} requests, {fields} fields (contexts and candidates), {len(differences)} differences")
    if differences:
        sys.exit(1)


if __name__ == "__main__":
    main()
