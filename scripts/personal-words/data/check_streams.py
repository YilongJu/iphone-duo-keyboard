"""Checks the cleaning rules on fixed examples, then checks every stream file that build_streams.py
wrote. The script stops at the first failure and prints what failed.

Stream checks:
- every unit has "kind", "text", "post" and "time"; posts appear in time order;
- a Chinese unit holds only Chinese characters, at most 12, and its words join to its text;
- a Chinese unit without "skip" has letters a to z that join its syllables, one syllable per
  character; a unit with "skip" has no letters;
- an English sentence has one typed entry per word, and a typed entry differs from its word
  exactly at the indexes listed in "slips";
- the manifest lists every file, and the files of each corpus and split match the plan.

Usage, from the repository root:
    uv run --no-project python -I -X utf8 scripts/personal-words/data/check_streams.py
"""
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(HERE))
import clean_text as clean  # noqa: E402

OUT = ROOT / "build" / "personal-words" / "streams"
PLAN_PERSONS = {"zhihu": 16, "v2ex": 16, "hn": 12, "blogs": 12}
HAN_ONLY = re.compile("^[" + clean.HAN + "]+$")
LETTERS = re.compile("^[a-z]+$")

EXAMPLES = [
    (clean.clean_zhihu, "## 标题\n\n> 别人说的话\n\n我用**Python**写了[一个脚本](https://x.cn/a)，见 https://a.com/b 。\n\n```\ncode()\n```\n[某篇文章](https://zhuanlan.zhihu.com/p/1)\n@某人 你好,谢谢!",
     "标题\n我用Python写了一个脚本，见 。\n你好，谢谢！"),
    (clean.clean_zhihu, "本文转载自某公众号，原文链接见下。", None),
    (clean.clean_zhihu, "全角ＡＢＣ１２３　空格", "全角ABC123 空格"),
    (clean.clean_v2ex, '<div class="reply_content">@<a href="/member/abc">abc</a> #3 说得对<br>看 <a href="https://x.com">https://x.com</a> 吧</div>',
     "说得对\n看 吧"),
    (clean.clean_hn, "&gt; quoted text<p>I don&#x27;t agree, see <a href=\"https://x.com\">x</a>.<p><pre><code>x = 1</code></pre>",
     "I don't agree, see ."),
    (clean.clean_blog, "\n\n  I saw urlLink this  site &amp; liked it.\n  ", "I saw this site & liked it."),
    (clean.clean_blog, "It\x92s fine\x85 ok", "It's fine... ok"),
]


def fail(message: str):
    sys.exit(f"FAIL: {message}")


def check_examples():
    for function, raw, expected in EXAMPLES:
        got = function(raw)
        if got != expected:
            fail(f"{function.__name__}({raw!r}) gave {got!r}, expected {expected!r}")
    print(f"cleaning examples: {len(EXAMPLES)} pass")


def check_chinese(path: Path, units: list[dict]):
    for number, unit in enumerate(units, 1):
        if unit["kind"] == "zh":
            text = unit["text"]
            if not HAN_ONLY.match(text) or len(text) > 12 or "".join(unit["words"]) != text:
                fail(f"{path}:{number}: bad Chinese unit {unit}")
            if unit.get("skip"):
                if "letters" in unit:
                    fail(f"{path}:{number}: skipped unit has letters")
            elif not LETTERS.match(unit["letters"]) or "".join(unit["syllables"]) != unit["letters"] or len(unit["syllables"]) != len(text):
                fail(f"{path}:{number}: bad letters {unit}")
        elif unit["kind"] not in ("en", "mark"):
            fail(f"{path}:{number}: unknown kind {unit['kind']}")


def check_english(path: Path, units: list[dict]):
    for number, unit in enumerate(units, 1):
        if unit["kind"] != "sentence" or len(unit["typed"]) != len(unit["words"]):
            fail(f"{path}:{number}: bad sentence unit")
        changed = [index for index, (word, typed) in enumerate(zip(unit["words"], unit["typed"])) if word != typed]
        if changed != [index for index, _ in unit["slips"]]:
            fail(f"{path}:{number}: typed words differ at {changed}, slips say {unit['slips']}")


def check_streams():
    manifest = json.loads((OUT / "manifest.json").read_text(encoding="utf-8"))
    for corpus, entry in manifest.items():
        for split in ("dev", "test"):
            listed = sorted(person["person"] for person in entry["persons"] if person["split"] == split)
            files = sorted(path.stem for path in (OUT / corpus / split).glob("*.jsonl"))
            if listed != files or len(files) != PLAN_PERSONS[corpus]:
                fail(f"{corpus}/{split}: manifest lists {len(listed)}, folder holds {len(files)}, plan says {PLAN_PERSONS[corpus]}")
            for person in files:
                path = OUT / corpus / split / f"{person}.jsonl"
                units = [json.loads(line) for line in path.read_text(encoding="utf-8").split("\n") if line]
                for unit in units:
                    if not all(key in unit for key in ("kind", "text", "post", "time")):
                        fail(f"{path}: unit without kind, text, post or time: {unit}")
                times = [unit["time"] for unit in units]
                if times != sorted(times):
                    fail(f"{path}: units are not in time order")
                (check_english if entry["plan"]["language"] == "en" else check_chinese)(path, units)
        print(f"{corpus}: {len(entry['persons'])} streams pass")


if __name__ == "__main__":
    check_examples()
    check_streams()
