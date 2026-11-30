"""Measures how candidate tokenizers split Chinese text, for the Chinese re-ranking model search.

Downloads tokenizer files only (no model weights) into a cache folder given on the command line.
For each tokenizer it reports:
  - Chinese characters per token on running text (two Wikipedia extracts plus a chat sample),
  - the share of the 1,000, 2,000, 3,500 and 6,000 most frequent single characters of
    Shared/pinyin-dictionary.txt that are one vocabulary entry (after about rank 1,800 this
    ranking holds rare characters and radicals, so the larger counts understate everyday coverage),
  - the number of vocabulary entries made only of CJK characters.

Usage, from the worktree root:
    uv run --with tokenizers --with sentencepiece --with huggingface_hub python -I \
        scripts/zh-lm/ime-research/measure_tokenizers.py <cache folder> <output json>
"""
import json
import re
import sys
import urllib.parse
import urllib.request
from pathlib import Path

from huggingface_hub import hf_hub_download, list_repo_files

ROOT = Path(__file__).resolve().parents[3]
CACHE = Path(sys.argv[1]).resolve()
OUTPUT = Path(sys.argv[2]).resolve()
CACHE.mkdir(parents=True, exist_ok=True)

CJK = re.compile(r"[㐀-䶿一-鿿豈-﫿]")
ONLY_CJK = re.compile(r"^[㐀-䶿一-鿿豈-﫿]+$")

# Chat-style text, written for this check: short daily messages like keyboard input.
CHAT = (
    "你今天下午有空吗？我想约你一起去喝咖啡。"
    "好的，我三点以后都可以，你定地方吧。"
    "那就去公司楼下那家新开的店，听说他们的拿铁很好喝。"
    "我刚下班，路上有点堵车，大概晚二十分钟到。"
    "没关系，你慢慢来，注意安全。"
    "明天的会议改到上午十点了，记得带上周的报告。"
    "收到，我今晚再把数据核对一遍，有问题再跟你说。"
    "周末要不要一起去爬山？天气预报说是晴天。"
    "可以啊，叫上小王和他女朋友吧，人多热闹一点。"
    "我妈让我回家吃饭，晚上可能没办法出来了，不好意思。"
    "这个手机的电池太不耐用了，用半天就没电了。"
    "你试试把后台的应用关掉，或者换一个省电模式。"
    "孩子发烧了，我请个假带他去医院看看。"
    "希望早点好起来，有需要帮忙的地方随时告诉我。"
    "谢谢你昨天的帮助，要不是你我真不知道怎么办。"
)

WIKI_TITLES = ["北京市", "智能手机"]


def fetch_wiki(title):
    path = CACHE / f"wiki-{title}.txt"
    if path.exists():
        return path.read_text(encoding="utf-8")
    query = urllib.parse.urlencode({
        "action": "query", "prop": "extracts", "explaintext": 1, "format": "json",
        "titles": title, "variant": "zh-cn",
    })
    request = urllib.request.Request(
        f"https://zh.wikipedia.org/w/api.php?{query}", headers={"User-Agent": "tokenizer-check/0.1"})
    with urllib.request.urlopen(request, timeout=60) as response:
        data = json.load(response)
    pages = data["query"]["pages"]
    text = next(iter(pages.values()))["extract"]
    if not text:
        raise RuntimeError(f"empty Wikipedia extract for {title}")
    path.write_text(text, encoding="utf-8")
    return text


def frequent_characters():
    totals = {}
    for line in (ROOT / "Shared" / "pinyin-dictionary.txt").read_text(encoding="utf-8").splitlines():
        _, word, frequency = line.split("\t")
        if len(word) == 1 and CJK.match(word):
            totals[word] = totals.get(word, 0.0) + float(frequency)
    ranked = sorted(totals, key=totals.get, reverse=True)
    if len(ranked) < 6000:
        raise RuntimeError(f"only {len(ranked)} single characters in the dictionary")
    return ranked


def hf_tokenizer(repo, filename="tokenizer.json"):
    from tokenizers import Tokenizer
    path = hf_hub_download(repo, filename, cache_dir=str(CACHE))
    tokenizer = Tokenizer.from_file(path)
    size = tokenizer.get_vocab_size(with_added_tokens=True)

    def encode(text):
        return tokenizer.encode(text, add_special_tokens=False).ids

    def decode_one(token_id):
        return tokenizer.decode([token_id], skip_special_tokens=False)

    def is_single(character):
        return len(encode(character)) == 1

    return encode, decode_one, size, is_single


def sp_tokenizer(repo, filename):
    import sentencepiece
    path = hf_hub_download(repo, filename, cache_dir=str(CACHE))
    processor = sentencepiece.SentencePieceProcessor(model_file=path)

    def encode(text):
        return processor.encode(text)

    def decode_one(token_id):
        return processor.id_to_piece(token_id).replace("▁", " ")

    # SentencePiece adds a word-start mark before a lone character, so encoding one character can
    # give two pieces although the character is a piece of its own. Look the character up instead.
    def is_single(character):
        return processor.piece_to_id(character) != processor.unk_id()

    return encode, decode_one, processor.get_piece_size(), is_single


def bert_tokenizer(repo):
    from tokenizers import BertWordPieceTokenizer
    path = hf_hub_download(repo, "vocab.txt", cache_dir=str(CACHE))
    tokenizer = BertWordPieceTokenizer(path, lowercase=True)
    vocab = [line for line in Path(path).read_text(encoding="utf-8").splitlines()]

    def encode(text):
        return tokenizer.encode(text, add_special_tokens=False).ids

    def decode_one(token_id):
        return vocab[token_id].removeprefix("##")

    known = set(vocab)

    def is_single(character):
        return character in known

    return encode, decode_one, len(vocab), is_single


def rwkv_tokenizer():
    path = CACHE / "rwkv_vocab_v20230424.txt"
    if not path.exists():
        url = "https://raw.githubusercontent.com/BlinkDL/ChatRWKV/main/tokenizer/rwkv_vocab_v20230424.txt"
        request = urllib.request.Request(url, headers={"User-Agent": "tokenizer-check/0.1"})
        with urllib.request.urlopen(request, timeout=60) as response:
            path.write_bytes(response.read())
    import ast
    table = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        first = line.index(" ")
        last = line.rindex(" ")
        token_id = int(line[:first])
        literal = ast.literal_eval(line[first:last])
        token = literal.encode("utf-8") if isinstance(literal, str) else literal
        if len(token) != int(line[last:]):
            raise RuntimeError(f"RWKV vocabulary line {token_id} has a wrong length")
        table[token] = token_id
    by_id = {value: key for key, value in table.items()}
    longest = max(len(token) for token in table)

    def encode(text):
        data = text.encode("utf-8")
        ids = []
        position = 0
        while position < len(data):
            for length in range(min(longest, len(data) - position), 0, -1):
                token_id = table.get(data[position:position + length])
                if token_id is not None:
                    ids.append(token_id)
                    position += length
                    break
            else:
                raise RuntimeError("RWKV vocabulary misses a byte")
        return ids

    def decode_one(token_id):
        return by_id[token_id].decode("utf-8", errors="replace")

    def is_single(character):
        return character.encode("utf-8") in table

    return encode, decode_one, len(table) + 1, is_single


def voltline_tokenizer():
    repo = "Voltline/vimeml-tiny-zh-v1"
    names = [name for name in list_repo_files(repo) if name.endswith(".model") and "token" in name.lower()]
    if len(names) != 1:
        raise RuntimeError(f"expected one SentencePiece file in {repo}, found {names}")
    return sp_tokenizer(repo, names[0])


TOKENIZERS = {
    "SmolLM2-135M (HuggingFaceTB/SmolLM2-135M)": lambda: hf_tokenizer("HuggingFaceTB/SmolLM2-135M"),
    "Qwen2.5-0.5B (Qwen/Qwen2.5-0.5B)": lambda: hf_tokenizer("Qwen/Qwen2.5-0.5B"),
    "Qwen3-0.6B (Qwen/Qwen3-0.6B-Base)": lambda: hf_tokenizer("Qwen/Qwen3-0.6B-Base"),
    "Gemma 3 270M (unsloth/gemma-3-270m)": lambda: hf_tokenizer("unsloth/gemma-3-270m"),
    "ERNIE-4.5-0.3B (baidu/ERNIE-4.5-0.3B-PT)": lambda: sp_tokenizer("baidu/ERNIE-4.5-0.3B-PT", "tokenizer.model"),
    "MiniCPM4-0.5B (openbmb/MiniCPM4-0.5B)": lambda: sp_tokenizer("openbmb/MiniCPM4-0.5B", "tokenizer.model"),
    "BLOOM-389m-zh (Langboat/bloom-389m-zh)": lambda: hf_tokenizer("Langboat/bloom-389m-zh"),
    "MiniMind2 (jingyaogong/MiniMind2)": lambda: hf_tokenizer("jingyaogong/MiniMind2"),
    "UER GPT-2 Chinese (uer/gpt2-chinese-cluecorpussmall)": lambda: bert_tokenizer("uer/gpt2-chinese-cluecorpussmall"),
    "VimeML tiny zh v1 (Voltline/vimeml-tiny-zh-v1)": voltline_tokenizer,
    "RWKV World (rwkv_vocab_v20230424)": rwkv_tokenizer,
}


def main():
    wiki = "".join(fetch_wiki(title) for title in WIKI_TITLES)
    texts = {"wikipedia": wiki, "chat": CHAT}
    characters = frequent_characters()
    results = {"texts": {name: len(CJK.findall(text)) for name, text in texts.items()}, "tokenizers": {}}
    for name, build in TOKENIZERS.items():
        encode, decode_one, size, is_single = build()
        row = {"vocab_size": size}
        for text_name, text in texts.items():
            tokens = len(encode(text))
            row[f"{text_name}_cjk_chars_per_token"] = round(len(CJK.findall(text)) / tokens, 3)
            row[f"{text_name}_tokens"] = tokens
        for top in (1000, 2000, 3500, 6000):
            single = sum(1 for character in characters[:top] if is_single(character))
            row[f"top{top}_single_token_share"] = round(single / top, 4)
        cjk_entries = 0
        for token_id in range(size):
            try:
                piece = decode_one(token_id).strip()
            except Exception:
                continue
            if piece and ONLY_CJK.match(piece):
                cjk_entries += 1
        row["cjk_only_vocab_entries"] = cjk_entries
        results["tokenizers"][name] = row
        print(name, row, flush=True)
    OUTPUT.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
