# Per-person text streams for the personal word count benchmark

These scripts build the text that the benchmark of `docs/personal-word-counts-design.md` types:
one stream per person, in time order, from four public corpora. The raw text and the streams
stay in `build/personal-words/` (the `build/` folder is not tracked). This folder holds only the
scripts and `stats.json`, which holds counts and no names or ids.

## Glossary

| Term | Meaning |
| --- | --- |
| person | One user name of a corpus: a Zhihu author, a V2EX commenter, a Hacker News user or one blogger. |
| post | One Zhihu answer, V2EX comment, Hacker News comment or blog post. |
| stream | The posts of one person, cleaned, in time order, cut to the target size and split into units. |
| unit | One line of a stream file. Chinese streams have the kinds `zh`, `en` and `mark`; English streams have the kind `sentence`. |
| slip | A typing error made by an operator of `scripts/typing-evaluation/keyboard_noise.py`. |

## Sources

| Corpus | File | License | Persons per split |
| --- | --- | --- | --- |
| `zhihu` | [KrisTHL181/zhihu-qa](https://huggingface.co/datasets/KrisTHL181/zhihu-qa), `shards/part-000060.jsonl.zst` | ODC-By 1.0. Attribution: KrisTHL181/zhihu-qa on Hugging Face. | 16 |
| `v2ex` | [networkcat/V2EX](https://huggingface.co/datasets/networkcat/V2EX), `data/comment/train-00000.parquet` | None given. The card says the data is published for archival purposes. The text stays on this PC, and only counts leave it. | 16 |
| `hn` | [OpenPipe/hacker-news](https://huggingface.co/datasets/OpenPipe/hacker-news), `data/train-00020-of-00039.parquet` | No license field. The comments belong to their authors under the Hacker News terms. Local research only. | 12 |
| `blogs` | [barilan/blog_authorship_corpus](https://huggingface.co/datasets/barilan/blog_authorship_corpus), `data/blogs.zip` (Schler et al. 2006) | The card says unknown. The original Bar-Ilan release is for non-commercial research. Local research only. | 12 |

`sources.json` pins the URL, the size and the SHA-256 of each file.

## Rebuild

From the repository root, on Windows with uv:

```
uv run --no-project python -I -X utf8 scripts/personal-words/data/fetch_sources.py
uv run --no-project --with zstandard --with pyarrow --with pypinyin --with opencc-python-reimplemented python -I -X utf8 scripts/personal-words/data/build_streams.py zhihu v2ex hn blogs
uv run --no-project python -I -X utf8 scripts/personal-words/data/check_streams.py
```

- `fetch_sources.py` downloads the four files (about 920 MB) into `build/personal-words/raw/` and checks their SHA-256.
- `build_streams.py` writes `build/personal-words/streams/<corpus>/<dev|test>/<person>.jsonl`, `build/personal-words/streams/manifest.json` and `scripts/personal-words/data/stats.json`. It takes about 10 minutes on one core. A rerun of one corpus replaces only that corpus.
- `check_streams.py` checks the cleaning rules on fixed examples and the format of every stream file.

## Cleaning

`clean_text.py` holds one function per source.

- Zhihu (Markdown): code blocks, formulas, tables, quoted lines (`> `), images, link cards on a line of their own, URLs, @mentions, copyright footers and Markdown marks go. A link inside a sentence keeps its text. An answer with a repost marker (转载自, 本文转自, 转自：, 原文链接, 原文地址, 原文出处, 文章来源：, 本文来源：) goes as a whole.
- V2EX (HTML): `<br>` becomes a line break. Links, images, frames, code, @mentions, floor references (`#12`), quoted lines and URLs go.
- Hacker News (HTML): paragraphs that quote another comment (`> `), code blocks, links and URLs go. Only live comments count; deleted and dead items and stories go.
- Blogs: the word `urlLink`, which marks a removed link in this corpus, goes, and so do URLs. A blogger with a date that is not an English `day,Month,year` date goes as a whole, because the posts cannot be put in time order.
- Width, Chinese corpora: full-width letters, digits and the ideographic space become half width, as a phone types them. An ASCII `, . ? ! : ; ( )` right after a Chinese character becomes the full-width mark that the Chinese keyboard types for that key.
- Width, English corpora: Unicode NFKC, and curly quotes become straight quotes.

## Selection rule

1. A person qualifies with at least 20 000 Chinese characters (`zhihu`, `v2ex`) or 20 000 words (`hn`, `blogs`) in the cleaned text of the whole source file. A Chinese character is a code point from U+4E00 to U+9FFF. A word is a run of Latin letters with inner apostrophes.
2. `v2ex` only: the pool keeps the qualifying persons whose English words per 100 Chinese characters are at least the median of all qualifying persons.
3. The pool, sorted by user name, is shuffled with `random.Random("personal-words-20261212-<corpus>-select")`. The first persons go to `dev`, the next to `test`.
4. Each person's posts run in time order, with ties broken by post id. Posts are added until the total reaches 20 000 Chinese characters (Chinese corpora) or 5 000 words (English corpora). A post that would take the total past 1.25 times the target is left out, and the cut ends there, when the total is already at least 0.8 times the target.

A person file is named by the first 16 hex digits of SHA-256 of `personal-words:<corpus>:<user name>`. The stream files hold post ids and times, so they stay in `build/`.

## Stream format

Chinese streams (`zhihu`, `v2ex`), one unit per line, in text order:

| Kind | Fields | Meaning |
| --- | --- | --- |
| `zh` | `text`, `words`, `letters`, `syllables` | A run of Chinese characters between marks, spaces, digits and Latin words, cut into dictionary words by the frequency cut of `scripts/zh-lm/predict/simulate.py` `Dictionary.segment` with `Shared/pinyin-dictionary.txt`, and packed into chunks of at most 12 characters at word boundaries. The Pinyin comes from `to_syllables` of `scripts/typing-evaluation/build_pinyin_cases.py` (pypinyin `lazy_pinyin`, `Style.NORMAL`). When `to_syllables` refuses the chunk, the unit has `"skip": true` and no letters. |
| `en` | `text` | A Latin word inside the Chinese text. It may hold digits after its first letter, as `IPv6`. |
| `mark` | `text` | One punctuation mark or symbol, a run of digits, or `"\n"` for a line break. |

Every unit also has `post` and `time` (UTC, ISO 8601), and `"space_before": true` when a space came before it. The unit texts of one post, with a space where `space_before` is set, give back the cleaned post exactly; the build stops if they do not.

English streams (`hn`, `blogs`), one sentence per line: `text` (the clean sentence), `words` (its Latin words), `typed` (the same words typed with slips, one entry per word), `slips` (pairs of word index and operator name), `post` and `time`.

Slips: a word gets one slip with probability `1 - (1 - 0.01) ** n`, where `n` is the count of its lower-case letters. The operator is drawn from `keyboard_noise.LETTER_OPERATORS` (neighbor key, missing letter, doubled letter, extra neighbor letter, swapped letters); when the drawn operator cannot change the word, the next one in a shuffled order is tried. The rate of 0.01 per letter is `SLIP_RATE` of `scripts/auto-language/detectors/lexicon_bayes.py`. `build_english_cases.py` and `build_external_english_cases.py` make one slip per case and set no rate for whole text. Capital letters never slip, because the operators act on lower-case keys only. The seed is `random.Random("personal-words-20261212-<corpus>-<person>-slips")`.

## Files

| File | Role |
| --- | --- |
| `sources.json` | URL, size, SHA-256 and license of each source file |
| `fetch_sources.py` | Downloads and checks the source files |
| `clean_text.py` | Cleaning and width rules |
| `build_streams.py` | Selection, cut, units, slips, manifest and `stats.json` |
| `check_streams.py` | Checks of the cleaning rules and of the stream files |
| `stats.json` | Counts per corpus, split and numbered person; no ids, names or dates |
