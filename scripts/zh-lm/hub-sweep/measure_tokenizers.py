"""Measure how each candidate tokenizer handles Simplified Chinese. Tokenizer files only, no weights.

Usage:
  uv run --no-project --with tokenizers --with sentencepiece python -I measure_tokenizers.py \
      <download_dir> <pinyin.dev.jsonl> <out_dir>

Text: the unique "intended" texts of the clean cases in scripts/typing-evaluation/cases/pinyin.dev.jsonl
(Tatoeba sentences cut into 2-3, 4-6, 7-12 and longer character spans). The same file gave the
Chinese characters per token in docs/model-speed-results.md (Table 5), so the numbers compare.

Metrics per tokenizer:
  zh_chars_per_token   all non-space characters / tokens, over every unique clean text
  tokens_per_word_2_3  mean tokens of a 2-3 character text (a typical candidate)
  single_token_chars   share of the distinct CJK characters in the text that are one token alone
  vocab_cjk_tokens     vocabulary entries that hold at least one CJK character
  vocab_cjk_multi      vocabulary entries that hold two or more CJK characters (word pieces)
"""
import ast
import json
import os
import sys

sys.stdout.reconfigure(encoding="utf-8")
dl, cases_path, out_dir = sys.argv[1], sys.argv[2], sys.argv[3]


def is_cjk(ch):
    o = ord(ch)
    return 0x4E00 <= o <= 0x9FFF or 0x3400 <= o <= 0x4DBF or 0x20000 <= o <= 0x2FFFF or 0xF900 <= o <= 0xFAFF


texts = {}
for line in open(cases_path, encoding="utf-8"):
    r = json.loads(line)
    if r["category"] != "clean":
        continue
    texts[r["intended"]] = r["length_bin"]
all_texts = sorted(texts)
words_2_3 = [t for t in all_texts if texts[t] == "2-3"]
chars = sorted({c for t in all_texts for c in t if is_cjk(c)})
print("texts", len(all_texts), "2-3 texts", len(words_2_3), "distinct CJK chars", len(chars))


def bytes_to_unicode():
    bs = list(range(ord("!"), ord("~") + 1)) + list(range(ord("¡"), ord("¬") + 1)) + list(range(ord("®"), ord("ÿ") + 1))
    cs = bs[:]
    n = 0
    for b in range(256):
        if b not in bs:
            bs.append(b)
            cs.append(256 + n)
            n += 1
    return {chr(c): b for b, c in zip(bs, cs)}


U2B = bytes_to_unicode()


def piece_text(tok, bytelevel):
    if bytelevel:
        try:
            return bytes(U2B[c] for c in tok).decode("utf-8")
        except (KeyError, UnicodeDecodeError):
            return ""
    return tok.replace("▁", "").replace("##", "")


class HF:
    def __init__(self, path):
        from tokenizers import Tokenizer
        self.t = Tokenizer.from_file(path)
        j = json.load(open(path, encoding="utf-8"))
        pre = json.dumps(j.get("pre_tokenizer")) + json.dumps(j.get("decoder"))
        self.bytelevel = "ByteLevel" in pre
        self.kind = (j.get("model") or {}).get("type")
        self.vocab = self.t.get_vocab(with_added_tokens=False)

    def encode(self, s):
        return self.t.encode(s, add_special_tokens=False).tokens


class Bert:
    def __init__(self, path):
        from tokenizers import BertWordPieceTokenizer
        self.t = BertWordPieceTokenizer(path, lowercase=True)
        self.bytelevel = False
        self.kind = "WordPiece (BERT vocab.txt, one CJK character per token)"
        self.vocab = self.t.get_vocab()

    def encode(self, s):
        return self.t.encode(s, add_special_tokens=False).tokens


class BBPE:
    def __init__(self, vocab, merges):
        from tokenizers import ByteLevelBPETokenizer
        self.t = ByteLevelBPETokenizer(vocab, merges)
        self.bytelevel = True
        self.kind = "byte-level BPE (vocab.json + merges.txt)"
        self.vocab = self.t.get_vocab()

    def encode(self, s):
        return self.t.encode(s).tokens


class SP:
    def __init__(self, path):
        import sentencepiece as spm
        self.t = spm.SentencePieceProcessor(model_file=path)
        self.bytelevel = False
        self.kind = "SentencePiece model"
        self.vocab = {self.t.id_to_piece(i): i for i in range(self.t.get_piece_size())}

    def encode(self, s):
        return self.t.encode(s, out_type=str)


class RWKVWorld:
    """Greedy longest match over UTF-8 bytes, as the RWKV World tokenizer does."""

    def __init__(self, path):
        self.bytelevel = False
        self.kind = "RWKV World trie (greedy longest byte match)"
        self.tok = {}
        for line in open(path, encoding="utf-8"):
            i = int(line[: line.index(" ")])
            rest = line[line.index(" ") + 1: line.rindex(" ")]
            v = ast.literal_eval(rest)
            b = v.encode("utf-8") if isinstance(v, str) else v
            self.tok[b] = i
        self.maxlen = max(len(b) for b in self.tok)
        self.vocab = {}
        for b, i in self.tok.items():
            try:
                self.vocab[b.decode("utf-8")] = i
            except UnicodeDecodeError:
                self.vocab[b.hex()] = i

    def encode(self, s):
        b = s.encode("utf-8")
        out = []
        i = 0
        while i < len(b):
            for L in range(min(self.maxlen, len(b) - i), 0, -1):
                if b[i: i + L] in self.tok:
                    out.append(b[i: i + L].decode("utf-8", errors="replace"))
                    i += L
                    break
            else:
                raise ValueError("byte not in vocab")
        return out


def load(d):
    files = os.listdir(d)
    def find(name):
        hits = [f for f in files if f == name or f.endswith("__" + name)]
        return os.path.join(d, hits[0]) if hits else None
    cls = ""
    if find("tokenizer_config.json"):
        cls = json.load(open(find("tokenizer_config.json"), encoding="utf-8")).get("tokenizer_class") or ""
    if find("rwkv_vocab_v20230424.txt"):
        return RWKVWorld(find("rwkv_vocab_v20230424.txt"))
    if "Bert" in cls and find("vocab.txt"):
        return Bert(find("vocab.txt"))
    if find("tokenizer.json"):
        try:
            return HF(find("tokenizer.json"))
        except Exception as e:
            print("  tokenizer.json failed:", e)
    if find("tokenizer.model"):
        return SP(find("tokenizer.model"))
    if find("vocab.json") and find("merges.txt"):
        return BBPE(find("vocab.json"), find("merges.txt"))
    if find("vocab.txt"):
        return Bert(find("vocab.txt"))
    return None


SPACE = {"▁", "Ġ", " ", ""}
results = {}
for repo_dir in sorted(os.listdir(dl)):
    d = os.path.join(dl, repo_dir)
    repo = repo_dir.replace("__", "/", 1)
    try:
        tk = load(d)
    except Exception as e:
        print(repo, "load error", e)
        results[repo] = {"error": str(e)}
        continue
    if tk is None:
        print(repo, "no tokenizer files")
        results[repo] = {"error": "no tokenizer files"}
        continue
    try:
        n_chars = 0
        n_tok = 0
        for t in all_texts:
            toks = [x for x in tk.encode(t) if x not in SPACE]
            n_chars += len(t.replace(" ", ""))
            n_tok += len(toks)
        w = [len([x for x in tk.encode(t) if x not in SPACE]) for t in words_2_3]
        single = sum(1 for c in chars if len([x for x in tk.encode(c) if x not in SPACE]) == 1)
        cjk_tokens = 0
        cjk_multi = 0
        for tok in tk.vocab:
            s = piece_text(tok, tk.bytelevel)
            k = sum(1 for c in s if is_cjk(c))
            if k:
                cjk_tokens += 1
            if k >= 2:
                cjk_multi += 1
        res = {
            "tokenizer_kind": tk.kind,
            "bytelevel": tk.bytelevel,
            "vocab_entries": len(tk.vocab),
            "zh_chars_per_token": round(n_chars / n_tok, 3),
            "tokens_per_word_2_3": round(sum(w) / len(w), 3),
            "single_token_chars": round(single / len(chars), 4),
            "vocab_cjk_tokens": cjk_tokens,
            "vocab_cjk_multi": cjk_multi,
            "example": tk.encode("我今天晚上想和朋友一起去吃火锅。"),
        }
    except Exception as e:
        print(repo, "measure error", e)
        results[repo] = {"error": str(e)}
        continue
    results[repo] = res
    print(f'{repo:55s} cpt={res["zh_chars_per_token"]:5.2f} w23={res["tokens_per_word_2_3"]:4.2f} '
          f'single={res["single_token_chars"]:.3f} vocab={res["vocab_entries"]} cjk={cjk_tokens} cjk2+={cjk_multi} '
          f'[{tk.kind}]')

with open(os.path.join(out_dir, "tokenizers.json"), "w", encoding="utf-8") as f:
    json.dump(results, f, ensure_ascii=False, indent=1)
