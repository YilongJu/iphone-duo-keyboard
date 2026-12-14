# Personal word counts: design

The keyboard counts the words and characters that the person commits, in English and in Chinese.
The counts raise the person's own words in the candidate ranking. A benchmark over per-person text
streams picks the settings.

## Glossary

| Term | Meaning |
| --- | --- |
| personal store | The file of counts on the phone. One entry per word, and one entry per word pair. |
| decayed count | The count of an entry, where each earlier use counts less: a use loses half its weight after `halfLife` counted words. |
| tick | A counter in the store that rises by 1 for each counted word. Decay runs in ticks, not in wall time. |
| word number | The place of a word in the lexicon file (`Shared/lexicon-pinyin.bin`, `Shared/lexicon-english.bin`). A rebuild of the lexicon changes it, so the store keeps text and spelling, and the keyboard looks the numbers up again when it loads the store. |
| personal table | The arrays that the Swift code builds from the store and hands to the C typing engine: word numbers with a value, and word pairs with a value. |
| personal value | The number that the engine adds to the log probability of a word (mode 1), or the person's log probability of the word (mode 2). |
| personal part | The sum of the personal values that the engine added along one reading. The engine returns it beside the score. |

## Why the current memory does not stop repeated corrections

- `PinyinEngine.learnedWords` (`Shared/PinyinEngine.swift:56-68`) keeps the last 4 picks for the exact typed letters. A learned word helps only when the person types exactly those letters again. The C search never sees it, so a learned word inside a longer sentence has no effect.
- The memory has no counts. One pick moves a word to the front, and the 3000-spelling limit drops an arbitrary spelling.
- English has no frequency memory at all. `KeptWords` keeps a word as typed after two take-backs, and nothing else learns.
- The Chinese model (`ChineseLanguageModel.swift`, `c = e + 0.5 l`) and the English model (`EnglishReranking.swift`) can overrule a word that the person uses every day.

## Method

The method is a count-based personal store whose values enter the log probability of each word
inside the C search. Every open-source input method that learns from the person works this way
(libime, librime, libpinyin, Mozc, Google PinyinIME, AOSP LatinIME). Fowler et al. (CHI 2015)
measured a 19% relative fall in word error rate on touch typing from a personal cache mixed into
the background model. Neural caches and on-device training do not fit the memory and the key
press time of a keyboard extension.

The benchmark compares three ways to turn counts into values:

1. **mdi** (unigram scaling, Kneser et al. 1997, as an additive value): `v = gamma * ln(1 + d / (mu * P_bg(w)))`. A word that the background model rates low gains more from the same count than a common word.
2. **count**: `v = gamma * ln(1 + d / kappa)`. The value ignores the background model.
3. **interpolate** (libime and Fowler et al.): `lp' = max(lp, ln((1 - lambda) * e^lp + lambda * P_person(w | previous)))`. The value can only raise a word.

Word pairs get `vp = gammaPair * ln(1 + dp / kappaPair)` in modes 1 and 2. In mode 3 the pair
enters through `P_person(w | previous) = (1 - beta) * P(w) + beta * P(w | previous)`.

## Personal store

Each entry keeps a decayed count `d`, the tick `t` of its last update, and its use count `n`.

```
decay(d, t, now) = d * 2^(-(now - t) / halfLife)        (halfLife = 0 means no decay)
record(entry, increment):
    entry.d = decay(entry.d, entry.t, tick) + increment
    entry.t = tick
    entry.n += 1
tick += 1 for each counted word
value(entry) = 0 while entry.n < minUses, otherwise the formula of the mode, at most cap
```

- Keys: Chinese words by (letters of the spelling, text), as ("nihao", "你好"). English words by lower-case text. Pairs by the keys of both words. A Chinese pair can span two commits, so a name built from single characters (李 then 雷) gets a pair entry.
- Increments: `pickIncrement` for a candidate that the person tapped or chose with a number key, and `defaultIncrement` for the first candidate committed by space or a mark. English: `typedIncrement` for a word left as typed, `correctedIncrement` for a correction the person kept, and `pickIncrement` for a word tapped in the strip.
- A take-back of an English correction removes the pending count of the correction and records the typed word with `pickIncrement`. The engine values stay at 0 or above, so the store never lowers a word.
- A count reaches the store when the word settles: at the next commit, or when the keyboard goes away, so a take-back can still cancel it.
- Capacity: `capacity` word entries and `2 * capacity` pair entries. Above that, the store drops the entries with the lowest decayed count.
- Each language has its own store and file, as each benchmark measured a store of one language. A shared store would let the words of one language move the ticks of the other language's decay.
- The stores live in the keyboard's own container (Application Support, folder `PersonalWords`), which is left out of the phone's backups, so the counts never leave the device. The app does not read them. The files are written after every `saveEvery` settled units and when the keyboard goes away.
- A broken file stops the keyboard with the path and the reason, by the project's rule to crash early.
- Fields that turn autocorrection off (`document.allowsAutocorrection == false`) teach nothing, as for corrections today.

## C engine interface

```c
typedef struct {
    const uint32_t *words;        /* ascending word numbers that have a value */
    const float *word_values;
    uint32_t word_count;
    const uint64_t *pairs;        /* ascending keys ((uint64_t)previous << 32) | word */
    const float *pair_values;
    uint32_t pair_count;
} duo_personal;
```

- `duo_params` gains `const duo_personal *personal` (NULL turns the feature off), `int personal_mode` (1 additive, 2 interpolate), `float personal_lambda` and `float personal_beta` for mode 2, and `float personal_prediction_weight` for the prediction strip. `duo_params_set` knows the floats.
- The word of every pair is also in `words`, with a value of 0 when it has no value of its own.
- The search adds the value where it scores a follower (`decode`, before `reach_targets`), in `word_after`, in `exact_word` and the score of the text as typed, and in both prediction functions. The skip of estimated words at the end of a node also visits the node's personal words, so a low word with a value is never skipped.
- `duo_result` and `duo_reading` gain `float personal`, the personal part of the reading.
- New calls: `duo_word_number` (spelling and text to word number), `duo_word_log_probability`, `duo_pinyin_segment` (the lexicon words of committed letters and text), and `duo_pinyin_readings_after` and `duo_convert_pinyin_after`, which start the search after a known previous word instead of the sentence start.
- With `personal == NULL` every result stays bit for bit the same as today. A test checks this.

## Ranking outside the engine

- The Chinese model rule becomes `c = e + 0.5 l + personalWeight * p`, where `p` is the personal part. The benchmark tunes `personalWeight`, including 0.
- The English rule `combined = score + 1.5 (lm + spaceAfter)` gets the same term.
- The old exact-letters memory either stays ahead of the readings, or goes and its data moves into the store. The benchmark decides.

## In the keyboard

| File | What it holds |
| --- | --- |
| `Shared/PersonalLearning.swift` | `PersonalLearningSettings.keyboard`, the one place of every setting; the store-to-table step `PersonalTableBuilder`; the unit rules `ChineseUnitRules`; the wait for the next commit `PersonalLanguageLearner`. |
| `Shared/PersonalLearner.swift` | The stores, their files, the tables of both engines, and the commits of the keyboard turned into store keys. |
| `Shared/KeyboardTextController.swift` | The commits that teach the store. |

- The learning and table rules copy `scripts/personal-words/bench_zh/simulate.py` (`learn_unit`, `fixed_words`, `Personal`). `Tests/personal-table-vectors.tsv` holds the tables of the simulation on random event streams, and the Swift tests check the Swift tables against them.
- Chinese unit: the candidates committed since the Pinyin letters were last empty, by the space bar, a tap, a number key or a mark, or by the delete key that takes the last letter out. The store keys come from `duo_pinyin_segment` of the joined letters and text. The first Chinese candidate that the row showed for all the letters gives the fixed words, also when the typed letters lead the row as an English word. A unit whose letters do not spell its text, as after a slip or a word completed from part of a syllable, teaches nothing.
- The previous Chinese word is the last word of the last unit. A mark that ends a sentence, an English word, plain letters, an emoji, a Chinese prediction and another text field clear it.
- English: the correction of each finished word gives the typed and the final words. A word left as typed counts `typedIncrement`, a correction `correctedIncrement`, a word of the strip and a word brought back by a take-back `pickIncrement`. The previous word is the word before the span, as the engine reads it (`KeyboardTextLogic.wordBeforeSpace`). A word read again, as after a delete of the space behind it, and a word with a semicolon whose first part the semicolon key committed, count once.
- An English word typed inside a Chinese sentence teaches neither store, because neither benchmark measured such words. It clears the previous Chinese word, as an English unit does in the Chinese benchmark.
- Fields that teach nothing: a field without autocorrection, and a field for a password, a user name, a one-time code or a card number (`KeyboardDocument.allowsLearning`), also when a password field shows its text.
- Place of the waiting unit: at the end of each action of the person, the learner finds where the text of the waiting unit ends in the field, and then follows each insert and delete (`PersonalLearner.charactersAfterWaitingUnit`). A cursor move or a change that the keyboard cannot follow makes the place unknown, and then no delete cancels the unit.
- Delete and take-back: a plain delete of the delete key or a delete of the Backward key into the text of the waiting unit cancels the unit. When the unit is a reading of two words whose first word stays in the field, the unit before it waits again. A take-back of a correction whose unit still waits cancels the correction and counts the typed words as picks. When the correction's unit settled already, the take-back counts nothing, so no word counts twice. The Redo key brings back the waiting units of its step.
- Table refresh: after each settled unit the unit's words and pairs get new values, and every `rebuildEvery` (200) units every entry does, as the Chinese benchmark measured. On one Zhihu person (4469 units, `build/personal-words/bench_zh/results/rebuild-check.json`), a rebuild every unit gave a first-candidate accuracy 0.11 points higher in mode count and 0.25 points higher in mode mdi. The English benchmark computed every value at each sentence, so between two rebuilds an untouched English value lacks up to 200 ticks of decay (a factor of at least 0.93 on its count with `halfLife` 2000).
- Each store loads when the engine of its language is attached, so a person who types one language never loads the other. The keyboard loads each file, builds each new table and writes each file on background queues. When the keyboard goes away, the writes run in the background, and the process asks iOS for the time to finish them (`ProcessInfo.performExpiringActivity`). A new keyboard controller with an engine of the same lexicon files keeps the word numbers and the values. On a full store (20000 words, 40000 pairs) in the WSL check, a rebuild takes about 80 to 90 ms on the main thread, the table sort about 14 to 20 ms, a load about 200 ms and a write about 150 to 175 ms.
- After a change of the English work area the learner computes the English table again with the new word numbers, because `setSupplement` takes the table off.

## Benchmark

- Data, each split by person into a development half and a test half:
  - Chinese: Zhihu answers (`KrisTHL181/zhihu-qa`, shard 60, ODC-By).
  - Chinese with English words: V2EX comments (`networkcat/V2EX`, comment shard 0; no license given, so the text stays on this PC and only counts are published).
  - English: Hacker News comments (`OpenPipe/hacker-news`) and the Blog Authorship Corpus.
- Each person's text runs in time order. The simulated person types each clause, takes the first candidate when it is right, and otherwise picks the candidate with the longest right start and goes on with the rest. The store learns after each clause (test, then train).
- Metrics: first-candidate accuracy per clause, picks per clause, character accuracy, and the repeat error rate: the share of wrong first candidates for letters that the person already had to fix before. English: word error rate after autocorrection, and the false correction rate.
- Harm check: each person types with the store of another person, and the existing cases `scripts/typing-evaluation/cases/pinyin.dev.jsonl` run with a full foreign store.
- The settings come from the development half. The test half gives the reported numbers once.
