# Chinese phrase benchmark: results

The candidate row keeps design C, the 10 characters of the Chinese model. On the test clauses,
design C saves 22.9% of key presses at the row width of the opened phone, and 16.7% at the closed
phone. Phrases of 2 to 8 characters that the model writes itself save 0.2 points more on the dev
clauses at best, for 2.2 model reads per commit in place of 1.

[zh-phrase-benchmark-design.md](zh-phrase-benchmark-design.md) defines the designs, the row by
width and the decision rule. Its terms keep their meaning here: a **boundary** is a place where
the typist has just committed text, **KSR** is the share of key presses that the row saves, and
**t** is the least step probability of a phrase.

## Decision

| Rule of the design document | Result |
| --- | --- |
| 1. Each design's setting | P1: t = 0.6. P3: t = 0.6. W: t = 0.6, Tw = 0.1. |
| 2. Highest dev KSR at the opened phone, and a design with fewer model reads within 0.5 points | P1 has the highest KSR, 23.53%. C is 0.23 points lower with 1 model read in place of 2.21, so C wins. |
| 3. The winner beats C by 1 point | Not needed: the winner is C. |
| 4. The test clauses | C: 22.9% at the opened phone, 16.7% at the closed phone. |

## Dev clauses

2,750 clauses. KSR in percent, each design at its best setting. "First item right" is the share
of boundaries where the first item starts the rest of the clause: how often the space bar types
the right text.

| Design | Opened phone | Closed phone | Opened, no text before | Model reads per boundary | First item right | Characters per tap |
| --- | --- | --- | --- | --- | --- | --- |
| C | 23.30 | 16.88 | 20.42 | 1.00 | 20.6 | 1.00 |
| P1, t = 0.6 | **23.53** | 16.96 | 20.64 | 2.21 | 17.6 | 1.06 |
| W, t = 0.6, Tw = 0.1 | 23.51 | 16.80 | 20.64 | 5.20 | 16.8 | 1.07 |
| P3, t = 0.6 | 22.93 | 15.83 | 19.91 | 5.15 | 12.6 | 1.09 |

A tap types 1.06 characters on average with P1. The model writes a phrase only where it is
sure of the next characters, and at the start of a clause it is seldom that sure. The phrases it
does write are plausible, such as 越来越 after 只会越来越难， and 防守者 after a sentence about a
defender.

The lower t, the more phrases the row shows, and the lower the KSR and the share of a right first
item: for P1, t = 0.2 gives 23.10% and 12.8%, and t = 0.6 gives 23.53% and 17.6%. A phrase in
front of the characters takes the first place and room in the row, and a wrong phrase there costs
more than its rare right tap saves.

## Test clauses, design C

2,750 clauses, read once after the choice.

| Measure | Opened phone | Closed phone |
| --- | --- | --- |
| KSR | 22.90 | 16.72 |
| First item right | 20.2 | 18.6 |

## Checks

- The model ran through the keyboard's C scorer with the model file of the keyboard, in WSL on the
  processor. A model answer kept its 1,024 most likely ids, and the cut changed no list.
- `scripts/zh-lm/predict/show_phrases.py` prints the rows of P1 and W at 12 dev boundaries beside
  their clauses, to check the phrases by eye.

## Not measured

- Phrases from the person's own typing, such as names and terms that the person types again. The
  benchmark clauses come from many writers, so they cannot measure a memory of one person.
- The row on the phone. The widths come from the layout file and `CandidateBar`, and the typist
  of the benchmark does not scroll the row.

## Files

- `scripts/zh-lm/predict/simulate_phrases.py`: the row by width, the phrases and the designs.
- `build/zh-lm/predict/results/phrases-dev.json`, `build/zh-lm/predict/results/phrases-test-C.json`.
