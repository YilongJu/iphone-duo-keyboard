# Personal table of the typing engine: checks and benchmark library

This folder holds the checks of the personal table in `Engine/duo_engine.c`, and the library
that the personal-word benchmark uses to call the engine from Python. The design is
`docs/personal-word-counts-design.md`, section "C engine interface".

## Glossary

| Term | Meaning |
| --- | --- |
| personal table | `duo_personal` in `Engine/duo_engine.h`: sorted word numbers with a value, and sorted word pairs with a value. |
| personal part | The sum of the changes that the personal values made to the log probabilities of one reading's words. The engine returns it in `duo_result.personal` and `duo_reading.personal`. |
| word number | The place of a word in a lexicon file, from `duo_word_number`. |

## Files

| File | What it does |
| --- | --- |
| `check_personal.c`, `run_check.sh` | The C check of every rule of the design. `out/check_personal.txt` holds its last output. |
| `invariance_dump.c`, `make_inputs.py`, `invariance.sh` | Builds the engine at git HEAD and the engine of the working tree, runs both over the dev cases, and compares every output bit for bit with no personal table. It also times both, and the new engine with a random table. `out/invariance.txt` holds the last summary. |
| `personal_shim.c`, `build_shim.sh` | The shared library `libpersonal_shim.so` for ctypes. |
| `personal_engine.py` | The Python wrapper of the library, with a smoke test. |
| `swift_check/` | Compiles `Shared/TypingEngine.swift` with the C engine in WSL and runs the same steps as `PersonalTableTests`. |

## Commands

Run every command in WSL (Ubuntu). The scripts strip the Windows line ends of the checkout
before they compile.

```bash
# The C check. "without-fix" also runs it on a copy of the engine whose skip of estimated
# words does not visit the personal words; the check of a deep word must fail there.
bash /mnt/d/Github/iphone-duo-keyboard/scripts/personal-words/engine/run_check.sh without-fix

# Bit-for-bit comparison with git HEAD and the timing (about 10 minutes, 8 jobs at low priority).
bash /mnt/d/Github/iphone-duo-keyboard/scripts/personal-words/engine/invariance.sh

# The ctypes library and the smoke test of the wrapper.
bash /mnt/d/Github/iphone-duo-keyboard/scripts/personal-words/engine/build_shim.sh

# The Swift wrapper.
bash /mnt/d/Github/iphone-duo-keyboard/scripts/personal-words/engine/swift_check/check_swift.sh
```

`build_shim.sh` writes the library to `$HOME/personal-words-shim/libpersonal_shim.so`. The
wrapper looks there, or at the path in the environment variable `PERSONAL_SHIM`.

## Using the wrapper

```python
from personal_engine import PersonalEngine, PINYIN, ENGLISH, NO_WORD

engine = PersonalEngine()                      # Pinyin lexicon, English lexicon with the work-area supplement, word table
xue = engine.word_number(PINYIN, "xue", "学")
engine.set(PINYIN, "personal_mode", 1)
engine.set_table(PINYIN, {xue: 1.5}, {})       # word number -> value, (previous, word) -> value
readings = engine.pinyin_readings("sheng", previous=xue)   # 8 readings, 4 per end, as the keyboard asks
words = engine.segment("woshixuesheng", "我是学生")         # [(word number, end offset in the letters), ...]
english = engine.english_readings("", "hwo")               # as EnglishTypingEngine.readings
```

Rules of a table (the engine refuses others with `duo_personal_check`):

- Set `personal_mode`, `personal_lambda` and `personal_beta` before `set_table`. The value rules
  depend on the mode, and the check runs when the table is set.
- The word of every pair is also a key of the words. In mode 1 give it 0 when it has no value
  of its own. In mode 2 the values are the person's log probabilities, so give it `-math.inf`.
- Mode 1: every value is a number of 0 or more. Mode 2: every value is 0 or less, a word value
  can be `-math.inf`, and a pair value must be a number. NaN and `math.inf` are refused in both.
- `personal_lambda` and `personal_beta` are numbers from 0 to 1, and `personal_prediction_weight`
  is a number of 0 or more. Mode 2 also needs `reading_cost_weight` 1, its default: mode 2
  mixes the engine's value of a word as a log probability, and only the weight 1 makes that
  value the log probability of the word's letters and text. The search calls return no results
  when a later `set` breaks this.
- English word numbers come from `word_number(ENGLISH, word, None)` for the word that the engine
  reads as the previous word, or with the lexicon's text. A word that only the supplement holds
  has `SUPPLEMENT_BIT` set.
