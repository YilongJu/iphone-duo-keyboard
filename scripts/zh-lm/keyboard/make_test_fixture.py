"""Writes Tests/chinese-model-fixture.json, the expected values of Tests/ChineseLanguageModelTests.swift.

All values come from the benchmark (scripts/zh-lm/bench), so the tests check the keyboard's code
against the code that measured option B of docs/zh-lm-benchmark.md:
- tokenizer: texts and their ids from the adapter "bert-chars" of bench_common.py, with the
  vocabulary build/zh-lm/models/wenzhong2-gpt2-110m-ft/hf/vocab.txt (the same bytes as
  Shared/wenzhong2-vocab.txt). The texts are contexts and readings of the dev lists and a few
  texts with white space, capitals, emoji and a combining mark.
- rule: dev cases with the engine scores, the model's numbers of zh_score and the index that the
  rule of evaluate.py picks with the setting of the model's result json.
- next: 12 dev contexts with the 10 most likely next ids of zh_predict_cli and the characters
  that design C of the prediction benchmark shows (scripts/zh-lm/predict/make_next_fixture.py).
- scorer: dev requests as texts and as token ids (the start token left out, the last 96 ids of the
  context) with zh_score's log probabilities.
  Each one has a decision gap of more than GAP: the combined score of the chosen reading beats
  every other reading, and the first reading's score plus the margin, by more than GAP. A small
  difference of the numbers on another processor so cannot change its choice.

Usage, from the worktree root: python scripts/zh-lm/keyboard/make_test_fixture.py
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "bench"))
from bench_common import BENCH, MODELS, ROOT, Adapter, read_jsonl, read_list  # noqa: E402

MODEL = "wenzhong2-gpt2-110m-ft"
VOCAB = MODELS / MODEL / "hf" / "vocab.txt"
SHIPPED_VOCAB = ROOT / "Shared" / "wenzhong2-vocab.txt"
OUT = ROOT / "Tests" / "chinese-model-fixture.json"
NEXT = ROOT / "build" / "zh-lm" / "predict" / "next_fixture.json"
START = 511
GAP = 0.5
EXTRA_TEXTS = [
    "", " ", "你好 世界", "你好\t世界\n", "Hello World", "hello world", "iPhone 15 Pro", "3.5元",
    "　全角空格", "a b", "x\u001cy", " ", "é", "😀表情", "“引号”", "……", "——",
]


def choose(engine, lm, w, m):
    combined = [e + w * l for e, l in zip(engine, lm)]
    best = max(range(len(combined)), key=lambda index: (combined[index], -index))
    return (best if combined[best] > combined[0] + m else 0), combined


def gap(combined, choice, m):
    others = [value for index, value in enumerate(combined) if index != choice]
    threshold = combined[0] + m if choice != 0 else None
    nearest = max(others) if others else float("-inf")
    if threshold is not None:
        nearest = max(nearest, threshold)
    if choice == 0:
        # The first reading leads while no other reading beats it by more than m.
        return min(combined[0] + m - value for value in others)
    return combined[choice] - nearest


def main():
    if VOCAB.read_bytes() != SHIPPED_VOCAB.read_bytes():
        raise SystemExit(f"{SHIPPED_VOCAB} differs from {VOCAB}")
    adapter = Adapter(f"bert-chars:{VOCAB}")
    result = json.loads((BENCH / "results" / f"{MODEL}.json").read_text(encoding="utf-8"))
    w, m = result["setting"]["w"], result["setting"]["m"]
    cases = [case for case in read_list("zh-context.dev") + read_list("tatoeba.dev") if case["candidates"]]
    scores = {}
    for set_name in ("zh-context.dev", "tatoeba.dev"):
        for row in read_jsonl(BENCH / "scores" / MODEL / f"{set_name}.jsonl"):
            scores[row["id"]] = row["lm_logprobs"]

    texts = list(EXTRA_TEXTS)
    for case in cases[::400]:
        texts += [case["context"], case["candidates"][0]]
    tokenizer = [{"text": text, "ids": adapter.encode(text)} for text in dict.fromkeys(texts)]

    rule, scorer = [], []
    changed = kept = 0
    for case in cases[::7]:
        lm = scores[case["id"]]
        choice, combined = choose(case["engine_scores"], lm, w, m)
        if (choice != 0 and changed < 150) or (choice == 0 and kept < 150):
            rule.append({"engine": case["engine_scores"], "lm": lm, "choice": choice})
            changed += choice != 0
            kept += choice == 0
        if len(scorer) < 40 and gap(combined, choice, m) > GAP and (choice != 0 or len(scorer) % 2 == 1):
            scorer.append({
                "id": case["id"], "context_text": case["context"], "candidate_texts": case["candidates"],
                "context": adapter.encode(case["context"])[-96:],
                "candidates": [adapter.encode(text) for text in case["candidates"]],
                "engine": case["engine_scores"], "lm": lm, "choice": choice,
            })
    if not NEXT.exists():
        raise SystemExit(f"{NEXT} is missing; run scripts/zh-lm/predict/make_next_fixture.py in WSL first")
    fixture = {"model": MODEL, "start_token": START, "w": w, "m": m, "decision_gap": GAP,
               "tokenizer": tokenizer, "rule": rule, "scorer": scorer,
               "next": json.loads(NEXT.read_text(encoding="utf-8"))}
    OUT.write_text(json.dumps(fixture, ensure_ascii=False, indent=0) + "\n", encoding="utf-8", newline="\n")
    print(f"{OUT}: {len(tokenizer)} texts, {len(rule)} rule cases ({changed} changed), {len(scorer)} scorer requests "
          f"({sum(1 for row in scorer if row['choice'] != 0)} changed)")


if __name__ == "__main__":
    main()
