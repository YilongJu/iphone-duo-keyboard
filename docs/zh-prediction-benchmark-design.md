# Chinese prediction benchmark: design

This document fixes the benchmark of Chinese predictions before any run. The benchmark picks
how the prediction strip fills in Chinese mode while no Pinyin letters wait.

## Terms

| Term | Meaning |
| --- | --- |
| Prediction | A Chinese word or character that the strip offers after the text before the cursor. A tap types it. |
| Strip | The prediction strip of the top row. In Chinese mode it shows predictions while the Pinyin buffer is empty. |
| Boundary | A place in a clause where the typist has just committed text, so the strip shows predictions. |
| Typist | The simulated person of this benchmark. |
| Key press | One press of a letter key, the space bar or a strip item. |
| KSR | Keystroke saving rate: 1 minus the key presses with the strip, divided by the key presses without it. |
| Model | wenzhong2-gpt2-110m-ft.Q4_K_M, the keyboard's Chinese model, through the keyboard's C scorer (`duo_lm_scorer_next_ids`, `duo_lm_scorer_score_ids`). |
| Model read | One request to the model. On the phone one request takes about 21 ms in the median. |

## Text

- Dev: the clean cases of `scripts/zh-lm/data/cases/zh-context.dev.jsonl` (2,000 clauses, 1,500 of
  them with the text before them) and of `scripts/typing-evaluation/cases/pinyin.dev.jsonl` (750
  Tatoeba sentences without text before them).
- Test: the clean cases of the two `test` files, read once, with the chosen design only.
- A case gives the text before the clause (`context`), the clause (`intended`) and one Pinyin
  syllable per character of the clause (`intended_pinyin`).

## The typist

The typist writes the clause after its context, one word at a time.

1. A word is a piece of the clause from a fixed cut. The cut uses the words of
   `Shared/pinyin-dictionary.txt` and picks the cut with the highest product of word
   frequencies. A character outside the dictionary is a word of its own.
2. Typing a word costs its Pinyin letters plus 1 press of the space bar to commit it. The letters
   come from `intended_pinyin`. The typist makes no slips, and the engine always gives the word.
3. At each boundary the strip shows its first k predictions. When one or more of them start the
   rest of the clause, the typist taps the longest of them for 1 key press and goes on after it.
   Otherwise the typist types the next word.
4. After a tap the cut of the rest of the clause starts again at the new place.

The boundaries are the start of the clause and the place after each commit or tap.

## Designs

Every design offers Chinese text only. Each list leaves out a text that is already in the list.

| Design | Predictions | Model reads per boundary |
| --- | --- | --- |
| U | The dictionary's most frequent words, the same at every boundary. No model. | 0 |
| C | The characters with the highest model probability right after the text. | 1 |
| A | Dictionary words w, ranked by log P(first character of w) + log share(w). P comes from the model. share(w) is the frequency of w divided by the total frequency of the dictionary words with the same first character. | 1 |
| A-save | The words of A, ranked by P(first character) × share(w) × letters(w). | 1 |
| R | The first 16 words of A, ranked by the model's full probability of the word after the text. | 3 |
| R-save | The words of R, ranked by that probability × letters(w). | 3 |

letters(w) is the count of Pinyin letters of w: the letters that a tap on w saves. R reads the 16
words in two requests of 8.

## Measure

- The main measure is the KSR over all dev clauses, at k = 4, 5, 6 and 7. The opened phone
  shows 4 to 7 items, and it comes first. The mean of these four KSR values decides.
- Second view: KSR at k = 3, 4 and 5 (the closed phone).
- The report also gives the share of clauses whose first word or longer is a prediction at the
  first boundary, and the KSR of the clauses with and without text before them.

## Decision rule

1. The design with the highest mean dev KSR at k = 4 to 7 wins.
2. A design with fewer model reads per boundary wins over it when its mean is lower by 0.5 points
   or less.
3. The keyboard gets the winner only when its mean beats U by 2 points or more.
4. The strip shows predictions at the start of a field (no text before the cursor) only when the
   winner beats U on the dev clauses without text before them.
5. The test clauses are read once, with the winner, to report its KSR. They do not change the
   choice.
