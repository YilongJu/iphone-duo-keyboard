# English words inside a Chinese sentence

The study chooses the rule that types a word inside a Chinese sentence as English, as "python" in "我用python写".

## Terms

| Term | Meaning |
| --- | --- |
| word | The letters typed inside a Chinese sentence since the Pinyin buffer was last empty. |
| L | The keyboard's calibrated log odds that the letters are Pinyin, leaned toward Chinese (`AutoLanguageDetector.logOdds` with `previousWasChinese` true). |
| parses | Every letter splits into Pinyin syllables, and the last syllable may be unfinished. |
| first letters | The letters are the first letters of a dictionary word of two or more syllables, as "nh" for 你好. |

## The rule

- A word of one letter, or of exactly one Pinyin syllable, stays Chinese.
- A word that parses becomes English at L of -1.4 or less.
- Another word becomes English at L of -1.35 or less, unless it reads as first letters.

## Data

- Chinese words: the first segments of the Chinese cases of `../cases`. The slipped clauses (`zh_clause_slip`) are counted apart.
- English words: every word of the `en_domain` cases, and the hand list `english_in_chinese.txt`.
- The thresholds come from the dev half, with at most 0.2 percent of the Chinese words without a slip typed as English.

## Results on the test half

| Words | Typed as English |
| --- | ---: |
| Pinyin clauses (`zh_clause`) | 0.0% |
| Single Pinyin words (`zh_word_commit`) | 0.2% |
| Clause initials (`zh_initials`) | 2.8% |
| Slipped Pinyin clauses | 0.2% |
| English words of software text | 91.4% |
| Hand list of English words in Chinese text | 79.6% |

The keyboard makes the most mistakes on clause initials such as "whqn" for 我会请你. The letter model reads those letters as English, and the dictionary has no word with those first letters.

## Files

| File | What it does |
| --- | --- |
| `study.py` | Scores the words, chooses the thresholds and writes `results.json`. |
| `english_in_chinese.txt` | The hand list of English words that people type in Chinese text. |
| `results.json` | The thresholds and the rates of both halves. |
| `swift_check/` | Compiles the Swift rule in WSL and checks it with the shipped model and dictionary. |

## Run

From the repository root:

```
PYTHONUTF8=1 uv run --with numpy --with wordfreq --with pypinyin python scripts/auto-language/word-in-chinese/study.py
wsl bash /mnt/d/Github/iphone-duo-keyboard/scripts/auto-language/word-in-chinese/swift_check/check_swift.sh
```
