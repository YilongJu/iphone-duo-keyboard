"""Cleaning rules for the per-person text streams: one function per source.

Each function takes the raw text of one post and returns the text a person would have typed, or
None when the whole post is a repost. The rules:

- Zhihu answers (Markdown): code blocks, formulas, tables, quoted lines ("> "), images, link
  cards on a line of their own, URLs, @mentions, copyright footers and Markdown marks go. A link
  inside a sentence keeps its text. An answer with a repost marker (转载自, 原文链接, ...) is a
  repost and goes as a whole.
- V2EX comments (HTML): <br> becomes a line break; links, images, embedded frames, code, @mentions,
  floor references ("#12"), quoted lines and URLs go.
- Hacker News comments (HTML): paragraphs that quote another comment ("> ..."), code blocks, links
  and URLs go.
- Blog posts: the corpus marks each removed link with the word "urlLink"; that word and URLs go.

Width: a phone types Latin letters, digits and the space at half width, and the Chinese keyboard
types Chinese punctuation at full width. normalize_chinese() turns full-width letters, digits and
the ideographic space into their half-width forms, and turns an ASCII mark right after a Chinese
character into the full-width mark the Chinese keyboard types for that key. normalize_english()
applies Unicode NFKC and types curly quotes as straight quotes.
"""
import html
import re
import unicodedata

HAN = "一-鿿"
URL = re.compile(r"(?:https?|ftp)://[^\s<>\"'　-〿！-～" + HAN + r"]+|www\.[A-Za-z0-9.-]+\.[A-Za-z]{2,}[^\s" + HAN + r"]*")
SPACES = re.compile(r"[ \t  -​　]+")
BLANK_LINES = re.compile(r"\n\s*\n+")

# Full-width letters and digits (U+FF10..FF19, FF21..FF3A, FF41..FF5A) to half width.
WIDTH = {code: code - 0xFEE0 for code in list(range(0xFF10, 0xFF1A)) + list(range(0xFF21, 0xFF3B)) + list(range(0xFF41, 0xFF5B))}
WIDTH[0x3000] = 0x20
# The full-width mark that the Chinese keyboard types for an ASCII mark key.
CHINESE_MARK = {",": "，", ".": "。", "?": "？", "!": "！", ":": "：", ";": "；", "(": "（", ")": "）"}
ASCII_MARK_AFTER_HAN = re.compile("(?<=[" + HAN + "])[ ]?([,.?!:;()])(?![0-9])")


def tidy(text: str) -> str:
    """One space for each run of spaces, no space at a line end, no empty lines."""
    lines = [SPACES.sub(" ", line).strip() for line in text.split("\n")]
    return "\n".join(line for line in lines if line)


def normalize_chinese(text: str) -> str:
    text = text.translate(WIDTH)
    return ASCII_MARK_AFTER_HAN.sub(lambda match: CHINESE_MARK[match.group(1)], text)


def normalize_english(text: str) -> str:
    text = unicodedata.normalize("NFKC", text)
    return text.translate({0x2018: "'", 0x2019: "'", 0x201B: "'", 0x201C: '"', 0x201D: '"', 0x00B4: "'"})


# ---- Zhihu ----

ZHIHU_REPOST = re.compile(r"转载自|本文转自|转自[:：]|原文链接|原文地址|原文出处|文章来源[:：]|本文来源[:：]")
ZHIHU_DROP_LINE = re.compile(r"著作权归|未经授权|转载必究|转载请|禁止转载|来源[:：]\s*知乎|^\s*作者[:：]|^\s*链接[:：]|^\s*编辑于|^\s*发布于")
MD_FENCE = re.compile(r"```.*?```|~~~.*?~~~", re.S)
MD_MATH = re.compile(r"\$\$.*?\$\$|\\\[.*?\\\]|\\\(.*?\\\)", re.S)
MD_IMAGE = re.compile(r"!\[[^\]]*\]\([^)]*\)")
MD_LINK = re.compile(r"\[([^\]]*)\]\([^)]*\)")
MD_LINK_LINE = re.compile(r"^\s*(?:[-*+]\s+|\d+[.)]\s+)?\[[^\]]*\]\([^)]*\)\s*$")
MD_INLINE_CODE = re.compile(r"`[^`\n]*`")
MD_HEADING = re.compile(r"^\s{0,3}#{1,6}\s*")
MD_LIST = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+")
MD_RULE = re.compile(r"^\s*(?:[-*_]\s*){3,}$")
MD_EMPHASIS = re.compile(r"\*+|_{2,}|~~")
HTML_TAG = re.compile(r"<[^>]+>")
# A mention runs from @ to the next space or mark; Zhihu names hold letters, digits, - and _.
MENTION = re.compile(r"@[^\s@,，。:：;；!！?？()（）\[\]【】]+")


def clean_zhihu(content: str) -> str | None:
    if ZHIHU_REPOST.search(content):
        return None
    text = MD_FENCE.sub("\n", content)
    text = MD_MATH.sub(" ", text)
    text = html.unescape(HTML_TAG.sub("", text))
    lines = []
    for line in text.split("\n"):
        stripped = line.strip()
        if stripped.startswith(">") or stripped.startswith("|") or MD_RULE.match(line) or ZHIHU_DROP_LINE.search(line):
            continue
        if MD_LINK_LINE.match(line):
            continue
        line = MD_IMAGE.sub("", line)
        line = MD_LINK.sub(lambda match: match.group(1), line)
        line = MD_INLINE_CODE.sub(" ", line)
        line = URL.sub(" ", line)
        line = MENTION.sub(" ", line)
        line = MD_HEADING.sub("", line)
        line = MD_LIST.sub("", line)
        line = MD_EMPHASIS.sub("", line)
        lines.append(line)
    return normalize_chinese(tidy("\n".join(lines)))


# ---- V2EX ----

V2EX_MENTION_LINK = re.compile(r"@\s*<a[^>]*>[^<]*</a>", re.I)
HTML_LINK = re.compile(r"<a\b[^>]*>.*?</a>", re.I | re.S)
HTML_DROP_ELEMENT = re.compile(r"<(pre|code|iframe|script|style)\b[^>]*>.*?</\1>", re.I | re.S)
HTML_BREAK = re.compile(r"<br\s*/?>|</?p\b[^>]*>|</?div\b[^>]*>|</?li\b[^>]*>", re.I)
FLOOR = re.compile(r"#\d+")
# V2EX member names hold only ASCII letters, digits, - and _.
V2EX_MENTION = re.compile(r"@[A-Za-z0-9_-]+")


def clean_v2ex(content: str) -> str | None:
    text = MD_FENCE.sub("\n", content)
    text = HTML_DROP_ELEMENT.sub("\n", text)
    text = V2EX_MENTION_LINK.sub(" ", text)
    text = HTML_LINK.sub(" ", text)
    text = HTML_BREAK.sub("\n", text)
    text = html.unescape(HTML_TAG.sub("", text))
    lines = []
    for line in text.split("\n"):
        if line.strip().startswith(">"):
            continue
        line = URL.sub(" ", line)
        line = V2EX_MENTION.sub(" ", line)
        line = FLOOR.sub(" ", line)
        lines.append(line)
    return normalize_chinese(tidy("\n".join(lines)))


# ---- Hacker News ----

HN_PARAGRAPH = re.compile(r"<p>", re.I)


def clean_hn(content: str) -> str | None:
    text = HTML_DROP_ELEMENT.sub("\n", content)
    text = HTML_LINK.sub(" ", text)
    paragraphs = []
    for paragraph in HN_PARAGRAPH.split(text):
        paragraph = html.unescape(HTML_TAG.sub("", paragraph)).strip()
        if not paragraph or paragraph.startswith(">"):
            continue
        paragraphs.append(URL.sub(" ", paragraph))
    return normalize_english(tidy("\n".join(paragraphs)))


# ---- Blogs ----

URL_LINK = re.compile(r"\burlLink\b")
# The blog files are read as latin-1, but their bytes 0x80..0x9F are Windows-1252 marks (0x85 is
# the ellipsis, 0x92 the apostrophe). Those bytes become their Windows-1252 characters; the five
# bytes that Windows-1252 leaves undefined go.
C1_AS_CP1252 = {}
for _byte in range(0x80, 0xA0):
    try:
        C1_AS_CP1252[_byte] = bytes([_byte]).decode("cp1252")
    except UnicodeDecodeError:
        C1_AS_CP1252[_byte] = None


def clean_blog(post: str) -> str | None:
    text = html.unescape(post.translate(C1_AS_CP1252))
    text = URL_LINK.sub(" ", text)
    text = URL.sub(" ", text)
    return normalize_english(tidy(text))
