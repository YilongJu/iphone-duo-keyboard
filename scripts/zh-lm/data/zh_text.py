"""Text rules shared by the Chinese corpus scripts in this folder.

Run order, from the worktree root (each script's docstring gives its full command):
1. download_sources.py      -> build/zh-lm/data/raw/
2. prepare_corpus.py        -> build/zh-lm/data/work/ (documents per split, training candidates)
3. build_context_cases.py   -> scripts/zh-lm/data/cases/zh-context.{dev,test}.jsonl
4. write_training_text.py   -> build/zh-lm/data/train.txt, heldout.txt
5. check_leakage.sh (WSL)   -> checks 4 with GNU grep, then runs check_splits.py

Terms used in all scripts of this folder:
- document: one unit of a source that stays whole: a dialogue (chat), an article (Wikipedia) or a
  web page (FineWeb-2). A document goes to exactly one split.
- split: dev, test, heldout or train. The split of a document comes from a hash of its source
  name and its document id, with a fixed seed (split_of).
- line: one message of a dialogue, or one paragraph of an article or a page.
- clause: a run of Chinese characters with a boundary mark (punctuation, a space, or the start or
  end of the line) on each side.
- Traditional share: the part of the Chinese characters of a text that the OpenCC
  Traditional-to-Simplified conversion changes.
"""
import hashlib
import re
from urllib.parse import urlparse

SEED = 20261128

# Chinese characters of the main CJK block, the same range as scripts/typing-evaluation/build_pinyin_cases.py.
HAN = re.compile(r"[一-鿿]")
CLAUSE = re.compile(r"[一-鿿]+")
# Marks that end a clause on either side. Digits, Latin letters, the middle dot of foreign names
# and signs such as % are left out: a clause next to them is part of a longer token.
BOUNDARY_MARKS = set("，。！？；：、,.!?;:“”‘’\"'（）()《》〈〉「」『』【】[]{}<>…～~—–　 \t")
SENTENCE_END = set("。！？!?")
ZERO_WIDTH = re.compile("[​‌‍⁠﻿]")
SPACES = re.compile(r"[ \t 　]+")
CONTROL = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")

# Split shares in thousandths of the documents of each source. A chat source has millions of
# documents, so a small share is enough for the dev and test cases.
SPLIT_SHARES = {
    "chat": {"dev": 5, "test": 5, "heldout": 5},
    "other": {"dev": 20, "test": 20, "heldout": 20},
}


def split_of(source: str, doc_id: str, style: str) -> str:
    """The split of one document: dev, test, heldout or train."""
    digest = hashlib.sha1(f"{SEED}:{source}:{doc_id}".encode("utf-8")).digest()
    bucket = int.from_bytes(digest[:8], "big") % 1000
    shares = SPLIT_SHARES["chat" if style == "chat" else "other"]
    low = 0
    for split in ("dev", "test", "heldout"):
        if bucket < low + shares[split]:
            return split
        low += shares[split]
    return "train"


def uniform_of(source: str, doc_id: str) -> float:
    """A second hash value in [0, 1) for each document, used to pick training documents."""
    digest = hashlib.sha1(f"{SEED}:pick:{source}:{doc_id}".encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big") / 2**64


def normalize_line(line: str) -> str:
    """Removes control and zero-width characters and folds runs of spaces into one space."""
    line = CONTROL.sub(" ", ZERO_WIDTH.sub("", line))
    return SPACES.sub(" ", line).strip()


def han_count(text: str) -> int:
    return len(HAN.findall(text))


def traditional_share(text: str, to_simplified) -> float:
    """The part of the Chinese characters that the Traditional-to-Simplified conversion changes."""
    han = han_count(text)
    if han == 0:
        return 0.0
    converted = to_simplified.convert(text)
    if len(converted) != len(text):
        # OpenCC t2s maps character to character, so the lengths match. A mismatch is a bug.
        raise ValueError(f"OpenCC changed the length of: {text[:80]}")
    return sum(1 for a, b in zip(text, converted) if a != b) / han


def join_segmented(utterance: str) -> str:
    """Removes the word-segmentation spaces of LCCC.

    LCCC puts a space between every two words. A space stays only between two ASCII letters or
    digits, as in "VIP 会员" -> "VIP会员" but "SEED 24" -> "SEED 24".
    """
    tokens = utterance.split()
    if not tokens:
        return ""
    out = [tokens[0]]
    for token in tokens[1:]:
        if out[-1][-1:].isascii() and out[-1][-1:].isalnum() and token[:1].isascii() and token[:1].isalnum():
            out.append(" ")
        out.append(token)
    return "".join(out)


def is_prose_line(line: str) -> bool:
    """A paragraph with at least one sentence end mark and at least 20 Chinese characters."""
    return han_count(line) >= 20 and any(mark in line for mark in SENTENCE_END)


# Web pages from these sites, or from a host with a label "news", are labeled "news".
NEWS_SITES = {
    "people.com.cn", "people.cn", "xinhuanet.com", "news.cn", "chinanews.com", "chinanews.com.cn",
    "cctv.com", "cntv.cn", "cnr.cn", "gmw.cn", "youth.cn", "ce.cn", "cri.cn", "chinadaily.com.cn",
    "china.com.cn", "thepaper.cn", "huanqiu.com", "cankaoxiaoxi.com", "bjnews.com.cn", "caixin.com",
    "yicai.com", "21jingji.com", "jiemian.com", "stcn.com", "cs.com.cn", "cnstock.com", "ycwb.com",
    "southcn.com", "nfnews.com", "dahe.cn", "hebnews.cn", "zjol.com.cn", "jschina.com.cn", "xinmin.cn",
    "ynet.com", "zaobao.com", "zaobao.com.sg", "ftchinese.com", "qianlong.com", "enorth.com.cn",
    "rednet.cn", "cqnews.net", "hinews.cn", "workercn.cn", "legaldaily.com.cn", "dzwww.com",
    "gxnews.com.cn", "jxnews.com.cn", "fjsen.com", "scol.com.cn", "kankanews.com", "jfdaily.com",
    "guancha.cn", "36kr.com", "huxiu.com", "tmtpost.com", "leiphone.com", "ithome.com", "cnbeta.com",
    "pingwest.com", "techweb.com.cn", "donews.com", "voachinese.com", "rfa.org", "dw.com",
    "epochtimes.com", "ntdtv.com", "dwnews.com", "bbc.com", "nytimes.com", "cnfol.com", "hexun.com",
    "chinatimes.com", "udn.com", "ettoday.net", "ltn.com.tw", "cna.com.tw", "hk01.com", "on.cc",
    "mingpao.com", "storm.mg", "worldjournal.com", "eastday.com", "takungpao.com", "wenweipo.com",
}
# Portal sites: only their news sections count.
PORTAL_SITES = {"sina.com.cn", "sina.cn", "sohu.com", "163.com", "qq.com", "ifeng.com", "china.com", "tom.com"}
NEWS_SECTIONS = {
    "news", "sports", "msports", "finance", "tech", "ent", "yule", "auto", "business", "mil", "world",
    "money", "new", "edu", "health", "fashion", "travel", "house", "society", "culture", "history", "military",
}


def site_of(host: str) -> str:
    parts = host.split(".")
    if len(parts) >= 3 and parts[-2] in {"com", "net", "org", "gov", "edu", "ac"} and len(parts[-1]) == 2:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:])


def is_news_url(url: str) -> bool:
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    labels = host.split(".")
    if "news" in labels:
        return True
    site = site_of(host)
    if site in NEWS_SITES:
        return True
    if site in PORTAL_SITES:
        if labels[0] in NEWS_SECTIONS:
            return True
        if site == "sohu.com" and parsed.path.startswith("/a/"):
            return True
        if site == "163.com" and ("/article/" in parsed.path or parsed.path.startswith("/dy/")):
            return True
    return False


# Words of gambling, adult and ad spam. A web page with two or more of them is left out, and a line
# with one of them is left out of a page that stays.
SPAM_WORDS = [
    "博彩", "六合彩", "时时彩", "北京赛车", "娱乐城", "赌场", "百家乐", "真人娱乐", "葡京", "威尼斯人", "太阳城",
    "棋牌", "开奖", "特码", "平码", "色情", "约炮", "代孕", "代开发票", "私服", "外挂", "裸聊", "一夜情", "老虎机",
    "投注", "体育在线", "现金网", "快三", "pk10", "网赌", "赌博", "彩金", "注册送", "开户送", "澳门赌",
]


def spam_word_count(text: str) -> int:
    return sum(1 for word in SPAM_WORDS if word in text)


EMPTY_BRACKETS = re.compile(r"[（(][\s，,；;：:、]*(?:学名|英语|英文|拉丁语|日语|韩语)?[\s，,；;：:、]*[）)]")


def remove_empty_brackets(line: str) -> str:
    """Removes brackets left empty where a Wikipedia template was dropped, as in 葛底斯堡（）."""
    return EMPTY_BRACKETS.sub("", line)


VARIANT_MARKUP = re.compile(r"-\{(.*?)\}-")


def resolve_variant_markup(text: str) -> str:
    """Replaces MediaWiki variant markup -{...}- with its mainland or plain text."""
    def pick(match):
        inner = match.group(1)
        flag, bar, rest = inner.partition("|")
        if bar and flag.strip() in {"H", "T", "D", "-"}:
            # Rules that change how the page shows other text, or its title. They show no text here.
            return ""
        if bar and flag.strip() in {"A", "R", "S", "N"}:
            inner = rest
        if ":" not in inner:
            return inner
        options = {}
        for part in inner.split(";"):
            if ":" in part:
                key, value = part.split(":", 1)
                options[key.strip()] = value.strip()
        for key in ("zh-cn", "zh-hans", "zh"):
            if key in options:
                return options[key]
        return next(iter(options.values()), "")
    return VARIANT_MARKUP.sub(pick, text)


def clause_spans(line: str):
    """Yields (start, end) of every clause of 2 to 20 characters with a boundary mark on each side."""
    for match in CLAUSE.finditer(line):
        start, end = match.span()
        if not 2 <= end - start <= 20:
            continue
        if start > 0 and line[start - 1] not in BOUNDARY_MARKS:
            continue
        if end < len(line) and line[end] not in BOUNDARY_MARKS:
            continue
        yield start, end


CONTEXT_MAX_CHARACTERS = 60
CONTEXT_MAX_SEGMENTS = 3
SEGMENT_END = re.compile(r"[，。！？；：、,.!?;:…～~]+[”’」』）)]*\s*")


def context_before(line: str, start: int) -> tuple[str, int]:
    """The text before the cursor, from the same line: up to 3 clauses or sentences and 60 characters.

    Returns the context and the number of whole segments it holds. A segment ends at a run of
    punctuation. When the segment right before the clause is longer than 60 characters, the
    context is its last 60 characters, and the count is 0 whole segments.
    """
    prefix = line[:start]
    if not prefix.strip():
        return "", 0
    cuts = [0] + [match.end() for match in SEGMENT_END.finditer(prefix) if match.end() < len(prefix)]
    # cuts are the start positions of the segments of the prefix.
    segments = [prefix[cuts[i]:cuts[i + 1]] for i in range(len(cuts) - 1)] + [prefix[cuts[-1]:]]
    chosen = []
    for segment in reversed(segments):
        if len(chosen) == CONTEXT_MAX_SEGMENTS or sum(map(len, chosen)) + len(segment) > CONTEXT_MAX_CHARACTERS:
            break
        chosen.insert(0, segment)
    if not chosen:
        return prefix[-CONTEXT_MAX_CHARACTERS:].lstrip(), 0
    return "".join(chosen).lstrip(), len(chosen)
