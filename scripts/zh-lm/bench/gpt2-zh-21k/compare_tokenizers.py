"""Compares three ways to cut text into ids for gpt2-zh-21k on 200 zh-context.dev requests.

  hf          the spec adapter "hf:DIR": AutoTokenizer of the snapshot (BertTokenizerFast built from
              vocab.txt and tokenizer_config.json, do_lower_case false), add_special_tokens=False
  slow        transformers BertTokenizer(vocab.txt, do_lower_case=False, tokenize_chinese_chars=True),
              the tokenizer class that config.json names, add_special_tokens=False
  bert-chars  the harness adapter "bert-chars:vocab.txt" (one id per character, whitespace dropped)

The requests are the first 200 unique zh-context.dev requests with a non-empty context, as in
model_checks/check_ids_model.py. The script counts the fields (contexts and candidates) where
each pair differs, counts [UNK] ids, and writes build/zh-lm/bench/checks/gpt2-zh-21k.tokenizers.json.

Usage (WSL, converter venv): python compare_tokenizers.py
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from bench_common import BENCH, Adapter, load_spec, read_list  # noqa: E402

COUNT = 200


def main():
    spec = load_spec("gpt2-zh-21k")
    from transformers import BertTokenizer
    hf = Adapter(spec["tokenizer"])
    vocab = Path(spec["hf_local_dir"]) / "vocab.txt"
    slow_tokenizer = BertTokenizer(str(vocab), do_lower_case=False, tokenize_chinese_chars=True)
    chars = Adapter(f"bert-chars:{vocab}")
    unk = slow_tokenizer.unk_token_id
    seen, cases = set(), []
    for case in read_list("zh-context.dev"):
        key = (case["context"], tuple(case["candidates"]))
        if case["context"] and case["candidates"] and key not in seen:
            seen.add(key)
            cases.append(case)
        if len(cases) == COUNT:
            break
    if len(cases) != COUNT:
        raise SystemExit(f"only {len(cases)} requests found")
    counts = {"fields": 0, "hf_vs_slow": 0, "hf_vs_bert_chars": 0, "fields_with_unk_hf": 0, "unk_ids_hf": 0,
              "ids_hf": 0}
    examples = []
    for case in cases:
        for index, text in enumerate([case["context"], *case["candidates"]]):
            counts["fields"] += 1
            a = hf.encode(text)
            b = slow_tokenizer.encode(text, add_special_tokens=False)
            c = chars.encode(text)
            counts["ids_hf"] += len(a)
            counts["unk_ids_hf"] += a.count(unk)
            counts["fields_with_unk_hf"] += unk in a
            if a != b:
                counts["hf_vs_slow"] += 1
            if a != c:
                counts["hf_vs_bert_chars"] += 1
                if len(examples) < 15:
                    examples.append({"id": case["id"], "field": index, "text": text,
                                     "hf": slow_tokenizer.convert_ids_to_tokens(a),
                                     "bert_chars": slow_tokenizer.convert_ids_to_tokens(c)})
            if a != b and len(examples) < 15:
                examples.append({"id": case["id"], "field": index, "text": text, "hf": a, "slow": b})
    result = {"requests": len(cases), **counts, "first_differences": examples}
    path = BENCH / "checks" / "gpt2-zh-21k.tokenizers.json"
    path.write_text(json.dumps(result, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({k: v for k, v in result.items() if k != "first_differences"}))
    for example in examples[:8]:
        print(json.dumps(example, ensure_ascii=False))


if __name__ == "__main__":
    main()
