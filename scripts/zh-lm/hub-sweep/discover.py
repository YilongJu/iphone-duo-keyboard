"""Sweep the Hugging Face Hub for small Chinese-capable causal language models.

Only metadata is fetched (the public /api/models listing). No weights.
Usage: uv run python -I discover.py <out_dir>
"""
import json
import sys
import time
import urllib.parse
import urllib.request

API = "https://huggingface.co/api/models"
UA = {"User-Agent": "hub-sweep-script/1.0"}
EXPAND = ["safetensors", "config", "downloads", "createdAt", "likes", "pipeline_tag", "tags", "lastModified"]
MIN_P = 5_000_000
MAX_P = 700_000_000


def get(url):
    req = urllib.request.Request(url, headers=UA)
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                body = r.read().decode("utf-8")
                link = r.headers.get("Link")
                return json.loads(body), link
        except Exception as e:  # network hiccup: retry, then raise
            if attempt == 3:
                raise
            print("retry", url, e, file=sys.stderr)
            time.sleep(3)


def next_link(link):
    if not link:
        return None
    for part in link.split(","):
        if 'rel="next"' in part:
            return part[part.index("<") + 1 : part.index(">")]
    return None


def build(params):
    q = [(k, v) for k, v in params.items()]
    q += [("expand[]", e) for e in EXPAND]
    return API + "?" + urllib.parse.urlencode(q)


def slim(m):
    st = m.get("safetensors") or {}
    cfg = m.get("config") or {}
    return {
        "id": m["id"],
        "params": st.get("total"),
        "dtypes": st.get("parameters"),
        "model_type": cfg.get("model_type"),
        "architectures": cfg.get("architectures"),
        "downloads": m.get("downloads"),
        "likes": m.get("likes"),
        "createdAt": m.get("createdAt"),
        "pipeline_tag": m.get("pipeline_tag"),
        "tags": [t for t in (m.get("tags") or []) if t.startswith(("license:", "base_model:")) or len(t) == 2],
    }


def sweep(params, max_pages):
    url = build(params)
    out = []
    for _ in range(max_pages):
        data, link = get(url)
        out += [slim(m) for m in data]
        url = next_link(link)
        if not url:
            break
    return out


def main():
    out_dir = sys.argv[1]
    found = {}

    def add(rows, source):
        for r in rows:
            prev = found.get(r["id"])
            if prev:
                prev["sources"].add(source)
            else:
                r["sources"] = {source}
                found[r["id"]] = r

    # Broad sweep: language tag zh, text generation, by downloads, then by likes and by recency.
    for sort in ["downloads", "likes", "createdAt"]:
        rows = sweep({"filter": "zh", "pipeline_tag": "text-generation", "sort": sort, "direction": "-1", "limit": "1000"}, 8)
        print("zh sweep", sort, len(rows), file=sys.stderr)
        add(rows, "zh-" + sort)

    terms = [
        "chinese", "zh", "minimind", "gpt2-chinese", "gpt2 chinese", "wenzhong", "mengzi", "bloom-zh", "bloom-389m",
        "belle", "tinyllama chinese", "tinyllama-chinese", "chinese-tinyllama", "rwkv", "rwkv7", "rwkv-6", "tinystories chinese",
        "tinystorieschinese", "tinystories-zh", "nanolm", "pinyin", "ime", "input method", "qwen2.5-0.5b", "qwen3-0.6b",
        "qwen3.5", "qwen3.6", "qwen3.8", "qwen4", "smollm2", "gemma-3-270m", "ernie-4.5-0.3b", "ernie", "minicpm4-0.5b", "minicpm",
        "hunyuan-0.5b", "lfm2-350m", "lfm2", "lfm2.5", "cdial-gpt", "ckiplab gpt2", "phi2-chinese", "chatlm-mini-chinese",
        "baby-llama2-chinese", "tiny chinese", "chinese small", "zh small", "llama chinese 0.1b", "0.1b", "0.2b", "0.3b",
        "100m chinese", "steel-llm", "mobilellm", "openpangu", "pangu", "telechat", "index-", "youtu", "xmodel", "yulan",
        "chinese-llama", "chinese-alpaca", "llama2-chinese", "qwen2-0.5b", "qwen1.5-0.5b", "smollm3", "nanochat chinese",
        "chinese-gpt", "gpt-chinese", "classical chinese", "wenyan", "poem chinese", "lyric chinese", "zh-tiny",
        "chinese-mamba", "mamba chinese", "pythia chinese", "chinese gpt-neo", "gpt-neo chinese", "keyboard",
    ]
    for t in terms:
        try:
            rows = sweep({"search": t, "sort": "downloads", "direction": "-1", "limit": "500"}, 2)
        except Exception as e:
            print("search failed", t, e, file=sys.stderr)
            continue
        print("search", t, len(rows), file=sys.stderr)
        add(rows, "search:" + t)

    allrows = list(found.values())
    for r in allrows:
        r["sources"] = sorted(r["sources"])
    with open(out_dir + "/hub_all.json", "w", encoding="utf-8") as f:
        json.dump(allrows, f, ensure_ascii=False, indent=1)

    small = [r for r in allrows if r["params"] and MIN_P <= r["params"] <= MAX_P]
    small.sort(key=lambda r: -(r["downloads"] or 0))
    with open(out_dir + "/hub_small.json", "w", encoding="utf-8") as f:
        json.dump(small, f, ensure_ascii=False, indent=1)
    noparams = [r for r in allrows if not r["params"]]
    print("total", len(allrows), "small", len(small), "no-param-info", len(noparams), file=sys.stderr)


if __name__ == "__main__":
    main()
