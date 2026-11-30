# Chinese prediction benchmark: results

The keyboard fills the prediction strip in Chinese mode with design C: the 10 characters that
the Chinese model finds most likely right after the text before the cursor. On the test clauses,
design C saves 17.5% of key presses at 4 to 7 shown items. Without the model, the dictionary's
most frequent words save 4.3% on the dev clauses.

[zh-prediction-benchmark-design.md](zh-prediction-benchmark-design.md) defines the typist, the
designs and the decision rule. Its terms keep their meaning here: a **boundary** is a place where
the typist has just committed text, **KSR** is the share of key presses that the strip saves, and
**k** is the count of shown predictions.

## Decision

| Rule of the design document | Result |
| --- | --- |
| 1. Highest mean dev KSR at k = 4 to 7 | C, 17.7% |
| 2. A design with fewer model reads within 0.5 points | None: C has the fewest model reads (1) of the model designs |
| 3. The winner beats U by 2 points or more | Yes, by 13.4 points |
| 4. Predictions at the start of a field | Yes: C saves 15.4% on the clauses without text before them, U 4.8% |

## Dev clauses

2,750 clauses, 71,152 key presses without the strip. KSR in percent.

| Design | k = 3 | k = 4 | k = 5 | k = 6 | k = 7 | Mean k = 4 to 7 | Mean k = 3 to 5 | Mean k = 4 to 7, no text before | First boundary hit, k = 5 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| U | 2.7 | 3.5 | 4.1 | 4.7 | 4.9 | 4.3 | 3.4 | 4.8 | 4.4 |
| C | 13.1 | 15.3 | 16.9 | 18.6 | 19.9 | **17.7** | 15.1 | 15.4 | 24.8 |
| A | 11.9 | 13.6 | 15.1 | 16.4 | 17.6 | 15.7 | 13.5 | 14.0 | 24.3 |
| A-save | 11.2 | 12.8 | 14.3 | 15.6 | 16.8 | 14.9 | 12.7 | 13.4 | 21.5 |
| R | 12.8 | 14.9 | 16.4 | 17.8 | 19.3 | 17.1 | 14.7 | 14.8 | 23.7 |
| R-save | 12.8 | 14.7 | 16.5 | 18.0 | 19.3 | 17.1 | 14.7 | 14.8 | 22.0 |

The more items the strip shows, the more key presses it saves, for every design. Single
characters (C) save more than whole words (A, R): a word item matches only when the whole word
comes next, and a character item matches whenever its character does.

"First boundary hit" is the share of clauses whose first word or longer is a prediction at the
start of the clause.

## Test clauses, design C only

2,750 clauses, read once after the choice.

| Clauses | k = 3 | k = 4 | k = 5 | k = 6 | k = 7 | Mean k = 4 to 7 |
| --- | --- | --- | --- | --- | --- | --- |
| All | 12.9 | 15.0 | 16.7 | 18.5 | 19.8 | 17.5 |
| 1,500 with text before them | | 16.7 | 18.6 | 20.1 | 21.4 | 19.2 |
| 1,250 without text before them | | 12.9 | 14.4 | 16.4 | 17.8 | 15.4 |

The test KSR is 0.2 points below the dev KSR. Text before the clause raises the KSR of design C
by 3.8 points at k = 4 to 7.

## Checks

- The model ran through the keyboard's C scorer (`duo_lm_scorer_next_ids`,
  `duo_lm_scorer_score_ids`) with the model file of the keyboard, in WSL on the processor.
- Each model answer kept its 1,024 most likely ids. For each boundary the simulator computed the
  best score a word outside that cut could get. The cut changed no list of C, A, R or R-save. It
  could change 1 list of A-save, of 11,581 boundaries. A-save is 2.8 points below C, so that list
  cannot change the choice.

## Not measured

- The phone's time of a prediction. The `duo:lm` test reports it ("predictions for the strip").
- Typists who commit more than one word at a time. The strip shows only after a commit, so such
  a typist sees fewer boundaries than the typist of this benchmark.
- More than 7 shown items. The keyboard hands the strip 10 characters, and the strip scrolls to
  the last 3.

## Files

- `scripts/zh-lm/predict/simulate.py`: the typist and the designs.
- `scripts/zh-lm/predict/zh_predict_cli.c`: the model requests through the keyboard's C scorer.
- `build/zh-lm/predict/results/dev.json`, `build/zh-lm/predict/results/test-C.json`: the results.
