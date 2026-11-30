"""Print the key config.json fields for every fetched candidate and compute parameter counts.

Usage: uv run python -I configs.py <download_dir> <out_dir>
Counts: total from config formulas; embedding = input table (+ untied output head, + learned positions).
"""
import json
import os
import sys

sys.stdout.reconfigure(encoding="utf-8")
dl, out_dir = sys.argv[1], sys.argv[2]
report = json.load(open(os.path.join(out_dir, "fetch_report.json"), encoding="utf-8"))


def g(c, *names, default=None):
    for n in names:
        if n in c and c[n] is not None:
            return c[n]
    return default


def count(c):
    mt = c.get("model_type")
    V = g(c, "vocab_size")
    H = g(c, "hidden_size", "n_embd", "d_model")
    L = g(c, "num_hidden_layers", "n_layer", "num_layers")
    tied = g(c, "tie_word_embeddings", default=True)
    if mt in ("gpt2", "openai-gpt"):
        P = g(c, "n_positions", "n_ctx")
        I = g(c, "n_inner") or 4 * H
        per = 2 * 2 * H + (H * 3 * H + 3 * H) + (H * H + H) + (H * I + I) + (I * H + H)
        emb = V * H + P * H
        total = emb + L * per + 2 * H
        return total, emb, True
    if mt == "gpt_neo":
        P = g(c, "max_position_embeddings")
        I = g(c, "intermediate_size") or 4 * H
        per = 2 * 2 * H + 3 * H * H + (H * H + H) + (H * I + I) + (I * H + H)
        emb = V * H + P * H
        return emb + L * per + 2 * H, emb, True
    if mt == "bloom":
        per = 2 * 2 * H + (H * 3 * H + 3 * H) + (H * H + H) + (H * 4 * H + 4 * H) + (4 * H * H + H)
        emb = V * H + 2 * H
        return emb + L * per + 2 * H, emb, True
    if mt == "phi":
        I = g(c, "intermediate_size")
        nh = g(c, "num_attention_heads")
        nkv = g(c, "num_key_value_heads") or nh
        hd = H // nh
        per = 2 * H + (H * nh * hd + nh * hd) + 2 * (H * nkv * hd + nkv * hd) + (nh * hd * H + H) + (H * I + I) + (I * H + H)
        emb = V * H
        head = 0 if tied else V * H + V
        return emb + L * per + 2 * H + head, emb + head, tied
    if mt in ("llama", "mistral", "qwen2", "qwen3", "minicpm", "phi3", "ernie4_5", "hunyuan_v1_dense", "olmo3",
              "gemma3_text", "minimind", "TinyStories", "doge"):
        I = g(c, "intermediate_size")
        nh = g(c, "num_attention_heads")
        nkv = g(c, "num_key_value_heads") or nh
        hd = g(c, "head_dim") or H // nh
        attn = H * nh * hd + 2 * H * nkv * hd + nh * hd * H
        if mt == "qwen2" or g(c, "attention_bias", default=False):
            attn += nh * hd + 2 * nkv * hd
        norms = 2 * H
        if mt in ("qwen3", "gemma3_text", "hunyuan_v1_dense", "olmo3") or g(c, "use_qk_norm", "qk_norm", default=False):
            norms += 2 * hd
        if mt == "gemma3_text":
            norms += 2 * H
        per = attn + 3 * H * I + norms
        emb = V * H
        head = 0 if tied else V * H
        return emb + L * per + H + head, emb + head, tied
    return None, None, tied


rows = []
for repo, info in report.items():
    d = os.path.join(dl, repo.replace("/", "__"))
    cfgs = [f for f in os.listdir(d) if f.endswith("config.json") and "tokenizer" not in f and "generation" not in f]
    for cf in cfgs:
        try:
            c = json.load(open(os.path.join(d, cf), encoding="utf-8"))
        except Exception as e:
            print(repo, cf, "bad json", e)
            continue
        tc = c.get("text_config")
        if isinstance(tc, dict):
            c = {**c, **tc}
        total, emb, tied = count(c)
        row = {
            "repo": repo, "cfg": cf, "model_type": c.get("model_type"), "arch": c.get("architectures"),
            "L": g(c, "num_hidden_layers", "n_layer", "num_layers"), "H": g(c, "hidden_size", "n_embd", "d_model"),
            "heads": g(c, "num_attention_heads", "n_head"), "kv": g(c, "num_key_value_heads"),
            "I": g(c, "intermediate_size", "n_inner"), "V": g(c, "vocab_size"), "tied": tied,
            "ctx": g(c, "max_position_embeddings", "n_positions", "n_ctx"),
            "total_formula": total, "embedding": emb, "safetensors_total": info.get("safetensors_total"),
            "license": info.get("license"), "createdAt": info.get("createdAt"), "downloads": info.get("downloads"),
        }
        rows.append(row)
        def m(x):
            return f"{x/1e6:7.1f}" if x else "      ?"
        print(f'{repo:52s} {str(row["model_type"]):18s} L={row["L"]} H={row["H"]} h={row["heads"]}/{row["kv"]} '
              f'I={row["I"]} V={row["V"]} tied={tied} ctx={row["ctx"]} total={m(total)} st={m(row["safetensors_total"])} '
              f'emb={m(emb)} lic={row["license"]} [{cf}]')

with open(os.path.join(out_dir, "configs.json"), "w", encoding="utf-8") as f:
    json.dump(rows, f, ensure_ascii=False, indent=1)
