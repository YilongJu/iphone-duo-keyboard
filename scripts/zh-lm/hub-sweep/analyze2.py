"""Second pass: small models that are likely original causal LMs, any download count.

Usage: uv run python -I analyze2.py <out_dir>
"""
import json
import sys

out_dir = sys.argv[1]
rows = json.load(open(out_dir + "/hub_small.json", encoding="utf-8"))
sys.stdout.reconfigure(encoding="utf-8")

NOT_CAUSAL = {"bert", "whisper", "t5", "mt5", "distilbert", "roberta", "modernbert", "deberta-v2", "xlm-roberta",
              "marian", "bart", "wav2vec2", "albert", "electra", "ernie", "ernie_m", "vision-encoder-decoder",
              "hubert", "lfm2_vl", "lfm2-vl", "minicpmv", "minicpmo", "qwen3_vl", "arktts", "arkasr", "ultravox"}
SKIP_WORDS = ["Gensyn-Swarm", "tiny-random", "bnb-4bit", "-GPTQ", "-AWQ", "FP8", "mlx-community", "W4A16", "int4",
              "BiRefNet", "-4bit", "-8bit", "nvfp4", "mxfp", "embedding", "Embedding", "reranker", "Reranker",
              "TTS", "ASR", "tts", "asr"]
BIG_BASES = ("google/gemma-3-270m", "unsloth/", "Qwen/", "HuggingFaceTB/", "LiquidAI/", "Gensyn/", "openai/",
             "google-bert/", "meta-llama/", "facebook/")


def base_of(r):
    b = [t[len("base_model:"):] for t in r["tags"] if t.startswith("base_model:") and t.count(":") == 1]
    return b[0] if b else None


keep = []
for r in rows:
    if r["model_type"] in NOT_CAUSAL:
        continue
    if any(w in r["id"] for w in SKIP_WORDS):
        continue
    b = base_of(r)
    if b and b.startswith(BIG_BASES):
        continue
    if r["params"] > 300e6:
        continue
    keep.append(r)

keep.sort(key=lambda r: r["createdAt"], reverse=True)
print(len(keep))
for r in keep:
    zh = "zh" in r["tags"]
    print(f'{r["createdAt"][:10]} {(r["downloads"] or 0):7d} {(r["likes"] or 0):4d} {r["params"]/1e6:7.1f}M '
          f'{str(r["model_type"]):20s} {"zh" if zh else "  "} {r["id"]}  base={base_of(r)}')
