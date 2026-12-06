# Auto language benchmark

The benchmark measures how well a detector tells, from the first letters a person types, that the person is typing Pinyin.
An "auto" keyboard starts in English and switches to Chinese when a detector says the letters are Pinyin.

## Terms

| Term | Meaning |
| --- | --- |
| stream | The exact characters a person types from the start of a sentence: lower case letters, apostrophe and single spaces, 40 characters at most. |
| prefix | The first k characters of a stream. k counts every typed character, spaces included. |
| first segment | The characters of a stream before its first space, or the whole stream when it has no space. |
| first space | The prefix that ends with the first space, or the whole stream when it has no space. |
| p | The number a detector gives a prefix: the probability, from 0 to 1, that the person types Pinyin. |
| switch | The keyboard goes to Chinese mode because p reached a threshold. |
| English false-switch rate | The share of English streams that switch. |
| Pinyin recall | The share of Chinese streams that switch. |
| target | An English false-switch rate the scorer fixes on the dev half: 0.5%, 1% or 2%. |

## What the benchmark measures

In English mode, a space ends a word. In Chinese mode, a space commits the first Chinese candidate.
Pinyin users usually type a whole clause with no spaces, such as "woxiangmaiyigeshouji", and then press space once.
So the binding decision falls at the first space of a sentence.
Before that space, the guess only changes what the candidate row shows.

English is the default, so a wrong switch of an English sentence costs the most.
The scorer therefore fixes the English false-switch rate on the dev half and reports the Pinyin recall at that rate.

## Case categories

`build_cases.py` writes `cases/dev.jsonl` and `cases/test.jsonl`. One line is one stream.

| Category | Language | Dev | Test | What the stream holds |
| --- | --- | ---: | ---: | --- |
| en_tatoeba | en | 2,999 | 2,996 | A whole Tatoeba English sentence, lower case, then a space. |
| en_tatoeba_slip | en | 1,000 | 1,000 | A Tatoeba sentence with one keyboard slip in the first word (neighbor key, dropped, doubled, extra or swapped letter). |
| en_domain | en | 2,298 | 2,299 | A sentence from the AI and software stream cases (StackExchange, GitHub, arXiv, Tatoeba), lower case, then a space. |
| zh_clause | zh | 1,500 | 1,496 | The Pinyin of a Chinese clause typed whole, then a space. |
| zh_clause_slip | zh | 1,394 | 1,387 | A clause with one slip kind of `pinyin.*.jsonl`, about 200 per kind, then a space. |
| zh_word_commit | zh | 1,000 | 1,000 | A clause typed word by word, with a space after each word. |
| zh_initials | zh | 600 | 600 | The first letter of each syllable of a clause of 2 to 4 characters, such as "dh " for 电话. |
| all English | en | 6,297 | 6,295 | |
| all Chinese | zh | 4,494 | 4,483 | |

The scorer also reports three hard subsets:

| Subset | Dev | Test | Streams |
| --- | ---: | ---: | --- |
| en_first_segment_parses_as_pinyin | 813 | 828 | English streams whose first word is valid Pinyin, such as "he", "you", "she", "can". |
| zh_slip_or_initials | 1,994 | 1,987 | The zh_clause_slip and zh_initials streams. |
| zh_first_segment_not_pinyin | 1,511 | 1,491 | Chinese streams whose first segment does not split into valid syllables. |

### Fields of a case

| Field | Meaning |
| --- | --- |
| id | `al-<split>-<category>-<number>` |
| split, language, category | `dev` or `test`; `en` or `zh`; a category from the table above. |
| stream | The typed characters. |
| first_segment | The characters before the first space. |
| first_segment_parses_as_pinyin | Every letter of the first segment splits into syllables of `data/pinyin_syllables.txt`. An apostrophe separates syllables. When the stream was cut inside its first segment, the last syllable may be a prefix of a syllable. |
| first_segment_is_english_word | The first segment is in `data/english_words.txt`. |
| cut | `none`, `word_end` (cut after the last space within 40 characters) or `inside_word` (no space within 40 characters, so cut at 40). |
| source | `tatoeba:<id>` or the source of the domain sentence. |
| detail | The slip kind, the domain stream kind, or the clause length group. |
| intended | The text the person means: the English sentence, or the Chinese clause (split into words for zh_word_commit). |

### How the streams are made

- English Tatoeba sentences come from the Tatoeba ids that `scripts/typing-evaluation/cases/english.*.jsonl` uses. The script reads each whole sentence from the cached Tatoeba export and splits it into words as `build_english_cases.py` does. Sentences that also feed `en_domain` are left out.
- `en_domain` text is lower case. The script removes every character other than letters, apostrophe and space, removes apostrophes at word edges, and makes runs of spaces single. A hyphenated word becomes one word ("per-sample" becomes "persample").
- `zh_clause` holds the 750 clean clauses of `pinyin.*.jsonl` and 750 more clauses per half. `zh_word_commit` and `zh_initials` use further new clauses. All new clauses (2,350 per half) come from the cached Tatoeba Mandarin export, with Pinyin from pypinyin as in `build_pinyin_cases.py`.
- `zh_word_commit` splits a clause into words by forward maximum matching on the hanzi column of `Shared/pinyin-dictionary.txt`. A character outside every word is a word.
- Every stream ends with the space typed after its last word, unless the 40-character cap cut it inside a word. About 5% of zh_clause and zh_clause_slip streams have no space for this reason.

### Keeping the halves apart

- A Tatoeba sentence with an even id goes to dev and one with an odd id goes to test.
- A new Chinese clause is used only when every Tatoeba sentence that holds it has the same id parity.
- The build drops a test stream whose exact text is also a dev stream. zh_initials keeps such repeats, because short streams such as "ws " repeat by chance.
- `checks/check_harness.py` confirms that no Tatoeba id and no stream outside zh_initials is in both halves.

### Rebuilding the cases

The build reads the Tatoeba exports that `build_pinyin_cases.py` and `build_english_cases.py` downloaded, and stops when their SHA-256 differs from the one the typing evaluation used.

```
PYTHONUTF8=1 uv run --with pypinyin --with opencc-python-reimplemented --with wordfreq \
    python scripts/auto-language/build_cases.py --tatoeba-cache D:/Github/iphone-duo-keyboard/build/typing-evaluation
```

Run every command in this README from the worktree root, `D:\Github\iphone-duo-keyboard\build\worktrees\auto-lang`.

## Rule: tune on dev, read test once

Tune every setting, threshold and model on the dev half only.
Run the test half once, at the end, for the final numbers.
Never special-case a test input.
`run_detector.py` fits every detector on `cases/dev.jsonl`, and the scorer sets every threshold on dev.

## Writing a detector

Subclass `Detector` in `detectors/base.py`, in a new file under `detectors/`:

```python
import benchmark
from detectors.base import Detector

class MyDetector(Detector):
    name = "my_detector"            # letters, digits, underscores; names the output files

    def fit(self, dev_cases):       # list of dicts from cases/dev.jsonl; test cases never arrive here
        ...

    def p_chinese(self, prefix):    # prefix of a stream; return a float from 0 to 1
        ...

    def size_bytes(self):           # bytes the method would ship in the app
        ...
```

- The runner creates the detector with no arguments and calls `fit` once. The runner then calls `p_chinese` for k = 1 to the stream length, stream by stream in file order.
- `p_chinese` must depend only on the prefix and the fitted state. A cache is fine when the same prefix always gets the same number.
- The scorer uses only the order of the numbers. Tied numbers cannot be split by a threshold. When the top dev English scores tie at 1.0, the threshold rises above 1 and recall falls to 0. Keep confident scores apart, for example by dividing a log-odds by a constant before the sigmoid.
- `benchmark.py` holds shared helpers: `pinyin_syllables()`, `parses_as_pinyin(segment, open_end)`, `english_words()`, `current_segment(prefix)`, `first_space_k(stream)`.
- `fit` receives the labels of the dev cases. A detector that needs a held-out part of dev for its own tuning must split dev itself.

## Running a detector

```
PYTHONUTF8=1 uv run --with numpy python scripts/auto-language/run_detector.py detectors.my_detector:MyDetector --split dev
```

Add the packages your detector imports with more `--with` options. `--split` is required: `dev` for tuning, `both` (or `test`) for the final run.

The runner writes, per half:

- `predictions/<name>.<split>.tsv`: one line per prefix, `id<TAB>k<TAB>p`, for k = 1 to the stream length. p is written with `repr()`, so the file keeps every digit.
- `predictions/<name>.<split>.meta.json`: `name`, `split`, `detector`, `written_by`, `size_bytes`, `calls`, `us_per_call` (mean microseconds per `p_chinese` call), `us_per_call_median`, `us_per_call_p99`, `fit_seconds`.

A detector that computes its numbers outside Python, such as the C engine in WSL, writes the same two files itself.
The meta file must hold at least `name`, `split`, `size_bytes` (a whole number), `us_per_call` and `calls` (the line count of the prediction file).
The scorer refuses a prediction file with a missing, repeated or unknown line, a k outside the stream, or a p outside 0 to 1.

## Scoring

```
PYTHONUTF8=1 uv run --with numpy python scripts/auto-language/score.py --split dev my_detector
PYTHONUTF8=1 uv run --with numpy python scripts/auto-language/score.py --split both my_detector
```

`--split dev` reads and prints the dev half only. `--split both` also reads the test half. The scorer takes one or more method names.

The scorer writes `results/<name>.json`, then rebuilds `results/summary.md` and `results/summary.json` from every results file.
The summary has one table per half. A method appears in the test table only after a `--split both` run.

### Measures

- Positions: k = 1 to 10, `first_space` and `second_space` (the prefix that ends with the second space, or the whole stream without one). At position k, the scorer uses only the streams with at least k characters, and reports how many.
- At each position: ROC AUC (the chance that a Chinese stream scores above an English stream, ties counting half).
- At each position, the scorer sets one threshold per target of 0.5%, 1% and 2%. A threshold is the lowest one at which at most the target share of dev English streams has p >= threshold. On each half, the scorer reports the Pinyin recall and the English false-switch rate at that threshold. The scorer also reports both rates at the fixed threshold p >= 0.5.
- Two-step policy: switch at the first k before the first space where p >= the early threshold. The early threshold lets at most 0.5% of dev English streams switch early. A stream that does not switch early switches at the first space when p >= the 1% threshold of that position. The scorer reports the final Pinyin recall, the final English false-switch rate and the early-switch rates. For the Pinyin streams that switch, the scorer also reports the median and 90th percentile of letters typed before the switch.
- Per category and per hard subset, the scorer reports three things. The first is the AUC against all streams of the other language. The second is the rate at each threshold: Pinyin recall for a Chinese group, English false-switch rate for an English group. The third is the two-step policy numbers. Every group uses the thresholds set on all dev streams.
- From the run: `size_bytes` and microseconds per call.

## Baselines

| Detector | File | What it does |
| --- | --- | --- |
| always_english | `detectors/always_english.py` | p = 0 for every prefix. |
| pinyin_parse | `detectors/pinyin_parse.py` | p = 1 when every letter of the current segment splits into valid syllables, and the last syllable may be a prefix of one; else p = 0. |

`results/summary.md` holds their numbers.
pinyin_parse gives p = 1 to more than 2% of dev English streams at the first space. So every target threshold is above 1, and its recall at the targets is 0.
Its own operating point appears in the column "at first space with p >= 0.5".

## Files

| Path | Content |
| --- | --- |
| `build_cases.py` | Builds the cases and the two data files. |
| `benchmark.py` | Paths, case loading, stream positions, the Pinyin parser. |
| `run_detector.py` | Fits a detector on dev and writes its prediction files. |
| `score.py` | Checks prediction files, writes results and the summary. |
| `detectors/` | `base.py` (the interface) and the baselines. |
| `checks/check_harness.py` | Checks the positions, the parser, the threshold rule, ROC AUC, the policy, the refusal of bad files, and the split. |
| `cases/` | `dev.jsonl`, `test.jsonl`. |
| `data/pinyin_syllables.txt` | 411 toneless syllables: every pypinyin reading of a GB2312 character, without n, ng, m, hm and hng, plus lue and nue. |
| `data/english_words.txt` | 28,827 English words: wordfreq tokens at Zipf 3.0 or more (once per million words), letters with at most one inner apostrophe. |
| `predictions/` | Prediction files (git ignores this folder). |
| `results/` | One JSON file per method, plus `summary.md` and `summary.json`. |

## Limits of the data

- Streams are lower case. A real keyboard also sees capital letters, which are an English signal the benchmark leaves out.
- Every Chinese stream is one clause. The benchmark has no Chinese sentence that starts with an English word. English sentences that start with a Chinese name are rare in the sources.
- Tatoeba English sentences are short, everyday sentences of 4 to 12 common words.
- Forward maximum matching splits some clauses in odd places, such as "三是" in "四 乘 三是 十二".
- zh_initials uses the first letter of each syllable, so "zh", "ch" and "sh" give "z", "c" and "s".

## The model in the keyboard

The keyboard ships char_ngram_n4_aug as `Shared/auto-language-english.bin` and
`Shared/auto-language-pinyin.bin`. `Shared/AutoLanguage.swift` reads the two files and adds the
calibration, the lean and the thresholds of the context study (`context/`).

- `export/export_letter_model.py` fits the model on dev, checks it against
  `predictions/char_ngram_n4_aug.test.tsv`, writes the two files, and writes
  `Tests/auto-language-vectors.tsv`.
- `export/check_swift.sh` compiles `Shared/AutoLanguage.swift` in WSL and checks the 315 vectors.
  `export/install_swift_wsl.sh` installs the Swift toolchain there.
- `export/show_log_odds.py` prints the keyboard's log odds for typed prefixes.
- `context/english_early_threshold.py` sets the log odds at which a sentence that started in
  Chinese switches to English before its first space: -3.68 from 2 letters on. At that threshold
  0.49% of dev and 0.16% of test Pinyin sentences switch early by mistake, and 61.7% of dev and
  61.2% of test English sentences switch before their first space. The numbers are in
  `context/english_early_threshold.json`.
