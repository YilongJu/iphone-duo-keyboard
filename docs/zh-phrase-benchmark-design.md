# Chinese phrase benchmark: design

This document fixes the second benchmark of the Chinese predictions before any run. It asks
whether phrases of 2 to 8 characters in the candidate row save more key presses than the single
characters that build 78 shows.

The typist, the text, the cut into words and the term KSR are those of
[zh-prediction-benchmark-design.md](zh-prediction-benchmark-design.md). This document changes
two things: the row shows its items by width, and the designs are new.

## Terms

| Term | Meaning |
| --- | --- |
| Item | One entry of the candidate row: a character, a word or a phrase. |
| Phrase | A text of 2 to 8 characters that the model writes itself, one character at a time. |
| Step | One character added to a phrase. The model reads the text and the phrase so far, and the step takes the most likely next token. |
| Step probability | The model's probability of the token that a step takes. |
| Row width | The width of the candidate row that shows items: about 420 points on the opened phone (669 points wide) and about 224 points on the closed phone (466 points wide), both with the Redo key hidden. |
| Model read | One request to the model (`duo_lm_scorer_next_ids` or `duo_lm_scorer_score_ids`). |

## What the typist sees

An item of n characters takes 20 × n + 20 points: the 20-point font and 10 points at each side
(`CandidateBar`). The typist sees the items in their order, as long as they fit into the row width
entirely. An item that does not fit, and every item after it, stays out of sight. The typist does
not scroll.

## Phrases

A phrase starts with a first character c. Each step reads the text before the cursor, c and the
characters after c so far. The step ends the phrase when the most likely token is not a character
of design C (a Chinese character that the dictionary lists as a word), when its probability is
below the threshold t, or when the phrase has 8 characters. A phrase of 1 character is no phrase.
The probability of a phrase is P(c) times its step probabilities.

## Designs

| Design | Items, in this order | Settings |
| --- | --- | --- |
| C | The 10 characters of design C (build 78). | None |
| P1 | The phrase from the most likely character, then the 10 characters. | t |
| P3 | The phrases from each of the 3 most likely characters, the most probable phrase first, then the 10 characters. | t |
| W | The phrase of P1, then up to 3 dictionary words, then the 10 characters. The words have 2 to 4 characters: the 3 most frequent words of each of the 8 most likely characters. The model scores each of these 24 words after the text, and the row shows the 3 words with the highest probability, of those at Tw or above. | t, Tw |

t takes the values 0.2, 0.3, 0.4, 0.5 and 0.6. Tw takes 0.02, 0.05 and 0.1. A list leaves out an
item that is already in it.

## Measure

- The main measure is the KSR of all dev clauses at the row width of the opened phone.
- Second view: the KSR at the row width of the closed phone, and the KSR of the clauses without
  text before them.
- The report also gives the model reads per boundary and the share of boundaries where the first
  item starts the rest of the clause. The first item is the one at the left end of the row, so
  this share says how often the place that the eye reaches first holds the right text.

## Decision rule

1. Each design takes the setting with its highest dev KSR at the opened phone.
2. The design with the highest dev KSR at the opened phone wins. A design with fewer model reads
   per boundary wins over it when its KSR is lower by 0.5 points or less.
3. The keyboard gets the winner only when it beats C by 1 point or more at the opened phone and
   loses at most 1 point to C at the closed phone. Otherwise the keyboard keeps C.
4. The test clauses are read once, with the winner and with C, to report their KSR. They do not
   change the choice.

The settings of each design come from the same dev clauses that rank the designs, so the dev KSR
of a design with more settings can be a little too high. The test clauses show the size of that
effect.
