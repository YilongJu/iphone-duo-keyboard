# Context study: previous language, manual override, second-space offer

The main benchmark scores every stream on its own, with no context.
In real use, the keyboard knows the language of the sentence before.
The study measures four things:

1. How much a prior from the previous sentence's language helps the first-space decision.
2. What changes when the previous language is the keyboard's own decision and nobody fixes it.
3. Which scope of the manual language key costs the fewest taps.
4. How many first-space errors a one-tap conversion offer after the second space would catch.

The study reads the prediction files of `char_ngram_n4_aug` (the recommended first method), `ensemble_top3` (the upgrade) and `lexicon_bayes`.
The calibration, every threshold and the choice of prior come from the dev half.
The test half was read once, in the final run, after every setting was fixed.

## Terms

| Term | Meaning |
| --- | --- |
| first-space decision | The keyboard's choice of language at the first space of a sentence: Chinese when the score reaches the threshold. |
| log odds | The calibrated score of a sentence: `a * logit(p) + c`, with p the method's first-space number. |
| Platt scaling | The logistic fit that gives `a` and `c`: label (Chinese = 1) on `logit(p)`, fitted on the dev streams. |
| chain | 20 sentences typed one after another. A chain also stands for one text field. |
| s | The true switch rate: the chance that the next sentence of a chain is in the other language. |
| prior | A number added to the log odds of every sentence after the first one of a chain: `+b` after Chinese, `-b` after English. |
| s0 | The switch rate the prior assumes. The prior strength is `b = min(log((1 - s0) / s0), cap)`. |
| cap | The highest b allowed, in log-odds units. |
| cold | No prior (b = 0). |
| previous language | The language the prior uses for the sentence before: the true one (the person fixed every error), or the keyboard's own decision (nobody fixed it). |
| English false switches | The share of English sentences that the keyboard decides as Chinese. |
| Pinyin recall | The share of Chinese sentences that the keyboard decides as Chinese. |
| wrong right after a switch | The share of wrong decisions among sentences whose language differs from the sentence before. |
| clear case | A sentence whose cold log odds are above 4 or below -4. |
| lock | After a tap on the language key, the keyboard keeps the tapped language and skips the detector. |

## Method

### Calibration

`study.py` fits Platt scaling on the dev streams' first-space p, one fit per method.

| Method | a | c |
| --- | ---: | ---: |
| char_ngram_n4_aug | 7.094 | -0.215 |
| ensemble_top3 | 9.076 | 0.046 |
| lexicon_bayes | 9.427 | -0.491 |

### Chains

- Each half gets its own chains, built from that half's streams only.
- The first sentence of a chain is Chinese or English with equal chance.
- Each next sentence keeps the language with chance 1 - s and switches with chance s.
- Each sentence is a stream drawn at random, with replacement, from the half's streams of that language.
- The study uses s = 0.02, 0.05, 0.10 and 0.20, with 10,000 chains of 20 sentences per half and per s.
- The seeds are fixed and listed in `results.json`. The dev and test chains use different seeds.
- Every method sees the same chains.

### Priors and thresholds

- The grid holds s0 = 0.05, 0.10, 0.20 and cap = 1, 2, 3, 4. The grid gives five distinct b values: 1.00, 1.39, 2.00, 2.20 and 2.94.
- Each method, s, prior and previous-language source gets its own threshold.
- The threshold is the lowest one at which at most 1% of the dev chains' English sentences switch.
- With the true previous language, the threshold comes straight from the scores. With the keyboard's own decisions, a decision can only fall when the threshold rises, so `study.py` finds the threshold by bisection.
- The same threshold then runs on the test chains.

### Choice of prior

The recommended prior has the lowest dev share of wrong sentences, averaged over the four s values.
The rule uses the keyboard's own decisions as the previous language.
A tie goes to the smaller b, then to the smaller cap.

## Results

Every cell reads "dev / test".

### Recommended settings

| Setting | Choice | Reason |
| --- | --- | --- |
| Prior | s0 = 0.20, cap 2, so b = 1.39 | Lowest mean dev error rate for all three methods. A cap of 2 or more leaves b at 1.39 for s0 = 0.20. |
| Previous language | The language the keyboard last used, after any manual fix | A fixed sentence feeds the true language to the prior, which removes the run of errors that the unfixed source shows. |
| Override scope | Until the end of the sentence | Fewest taps at every s and for every method. Every lock scope adds taps when the language switches back. |
| Second-space offer | Offer the one-tap conversion | Catches 95% to 100% of English sentences wrongly decided as Chinese, at about 1% wrong offers. |

### 1. Prior from the previous language

The prior raises Pinyin recall at the same 1% English false-switch rate. Most of the gain is on zh_initials.
The cost is more wrong decisions on the sentence right after a switch, and more false switches on English sentences with a Pinyin-like first word.
The table uses the true previous language.

char_ngram_n4_aug, s = 0.05

| Prior | b | English false switches | English, Pinyin-like first word | Pinyin recall | zh_initials | zh_word_commit | Wrong right after a switch | All sentences wrong |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| cold | 0.00 | 0.96% / 1.18% | 3.6% / 4.5% | 98.1% / 98.1% | 88.1% / 88.4% | 98.9% / 98.9% | 1.4% / 1.3% | 1.45% / 1.54% |
| s0 = 0.20, cap 1 | 1.00 | 1.00% / 1.06% | 4.3% / 4.9% | 99.0% / 98.9% | 94.6% / 93.7% | 99.2% / 99.2% | 4.5% / 3.8% | 0.99% / 1.08% |
| s0 = 0.20, cap 2 | 1.39 | 0.99% / 1.04% | 4.4% / 4.8% | 99.2% / 99.0% | 96.1% / 94.5% | 99.2% / 99.2% | 5.1% / 4.3% | 0.88% / 1.02% |
| s0 = 0.10, cap 2 | 2.00 | 0.99% / 1.02% | 4.8% / 5.2% | 99.4% / 99.2% | 97.0% / 95.4% | 99.4% / 99.4% | 7.1% / 7.0% | 0.79% / 0.92% |
| s0 = 0.05, cap 3 | 2.94 | 1.00% / 1.04% | 5.2% / 5.4% | 99.3% / 99.3% | 96.5% / 95.9% | 99.3% / 99.5% | 10.7% / 10.2% | 0.84% / 0.88% |

char_ngram_n4_aug, s = 0.10

| Prior | b | English false switches | English, Pinyin-like first word | Pinyin recall | zh_initials | zh_word_commit | Wrong right after a switch | All sentences wrong |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| cold | 0.00 | 0.99% / 1.18% | 3.9% / 4.8% | 97.9% / 98.1% | 87.5% / 88.1% | 98.8% / 98.8% | 1.5% / 1.5% | 1.52% / 1.57% |
| s0 = 0.20, cap 1 | 1.00 | 0.96% / 0.97% | 4.1% / 4.3% | 98.7% / 98.7% | 92.5% / 92.3% | 99.0% / 99.0% | 3.4% / 2.5% | 1.14% / 1.16% |
| s0 = 0.20, cap 2 | 1.39 | 0.99% / 1.06% | 5.0% / 5.5% | 98.6% / 98.5% | 92.2% / 91.7% | 98.7% / 98.5% | 5.2% / 5.1% | 1.22% / 1.30% |
| s0 = 0.10, cap 2 | 2.00 | 1.00% / 1.02% | 5.3% / 5.3% | 98.6% / 98.5% | 92.8% / 92.1% | 98.7% / 98.5% | 6.4% / 6.2% | 1.18% / 1.27% |
| s0 = 0.05, cap 3 | 2.94 | 0.99% / 0.97% | 5.6% / 5.4% | 98.2% / 98.0% | 91.2% / 89.9% | 97.5% / 97.6% | 10.6% / 10.8% | 1.41% / 1.51% |

ensemble_top3, s = 0.05

| Prior | b | English false switches | English, Pinyin-like first word | Pinyin recall | zh_initials | zh_word_commit | Wrong right after a switch | All sentences wrong |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| cold | 0.00 | 0.99% / 1.24% | 3.6% / 5.1% | 99.4% / 99.3% | 97.1% / 96.0% | 99.6% / 99.4% | 0.7% / 0.9% | 0.78% / 0.99% |
| s0 = 0.20, cap 1 | 1.00 | 1.00% / 1.26% | 3.9% / 5.2% | 99.7% / 99.6% | 98.9% / 98.2% | 99.7% / 99.4% | 1.7% / 1.6% | 0.62% / 0.81% |
| s0 = 0.20, cap 2 | 1.39 | 1.00% / 1.11% | 4.5% / 5.2% | 99.8% / 99.7% | 99.0% / 98.5% | 99.8% / 99.4% | 2.7% / 1.9% | 0.61% / 0.72% |
| s0 = 0.10, cap 2 | 2.00 | 1.00% / 1.06% | 5.4% / 5.5% | 99.8% / 99.8% | 99.1% / 98.8% | 99.9% / 99.7% | 4.1% / 3.6% | 0.59% / 0.65% |
| s0 = 0.05, cap 3 | 2.94 | 0.99% / 1.14% | 5.1% / 6.1% | 99.9% / 99.8% | 99.4% / 99.0% | 99.9% / 99.8% | 6.1% / 6.2% | 0.55% / 0.67% |

ensemble_top3, s = 0.10

| Prior | b | English false switches | English, Pinyin-like first word | Pinyin recall | zh_initials | zh_word_commit | Wrong right after a switch | All sentences wrong |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| cold | 0.00 | 1.00% / 1.17% | 3.9% / 5.4% | 99.4% / 99.2% | 96.8% / 96.0% | 99.6% / 99.4% | 0.8% / 1.0% | 0.80% / 0.96% |
| s0 = 0.20, cap 1 | 1.00 | 1.00% / 1.16% | 4.0% / 5.5% | 99.6% / 99.6% | 98.0% / 98.2% | 99.6% / 99.4% | 1.5% / 1.6% | 0.70% / 0.77% |
| s0 = 0.20, cap 2 | 1.39 | 0.99% / 1.04% | 4.8% / 4.9% | 99.7% / 99.6% | 98.4% / 98.2% | 99.6% / 99.4% | 2.1% / 1.8% | 0.66% / 0.71% |
| s0 = 0.10, cap 2 | 2.00 | 1.00% / 1.16% | 5.3% / 6.3% | 99.7% / 99.7% | 98.3% / 98.3% | 99.8% / 99.7% | 3.0% / 3.3% | 0.65% / 0.73% |
| s0 = 0.05, cap 3 | 2.94 | 1.00% / 0.91% | 5.7% / 4.5% | 99.6% / 99.5% | 97.8% / 97.5% | 99.7% / 99.5% | 5.3% / 4.6% | 0.71% / 0.69% |

The more often the language switches, the less the prior helps.
For char_ngram_n4_aug at s = 0.20, the recommended prior makes slightly more errors than cold.

All sentences wrong, recommended prior (s0 = 0.20, cap 2) against cold:

| Method | Prior | s = 0.02 | s = 0.05 | s = 0.10 | s = 0.20 |
|---|---|---:|---:|---:|---:|
| char_ngram_n4_aug | cold | 1.50% / 1.57% | 1.45% / 1.54% | 1.52% / 1.57% | 1.47% / 1.53% |
| char_ngram_n4_aug | recommended, true previous language | 0.76% / 0.95% | 0.88% / 1.02% | 1.22% / 1.30% | 1.54% / 1.61% |
| char_ngram_n4_aug | recommended, keyboard's own decision | 0.79% / 0.97% | 0.95% / 1.04% | 1.26% / 1.22% | 1.60% / 1.67% |
| ensemble_top3 | cold | 0.74% / 0.97% | 0.78% / 0.99% | 0.80% / 0.96% | 0.81% / 1.02% |
| ensemble_top3 | recommended, true previous language | 0.58% / 0.75% | 0.61% / 0.72% | 0.66% / 0.71% | 0.73% / 0.80% |
| ensemble_top3 | recommended, keyboard's own decision | 0.59% / 0.75% | 0.62% / 0.73% | 0.66% / 0.71% | 0.73% / 0.80% |
| lexicon_bayes | cold | 1.45% / 1.51% | 1.50% / 1.60% | 1.47% / 1.58% | 1.50% / 1.61% |
| lexicon_bayes | recommended, true previous language | 0.75% / 0.84% | 0.80% / 0.94% | 1.01% / 1.13% | 1.09% / 1.14% |
| lexicon_bayes | recommended, keyboard's own decision | 0.76% / 0.88% | 0.83% / 0.97% | 0.99% / 1.04% | 1.10% / 1.15% |

#### Clear cases keep their accuracy

Clear cases are sentences with cold log odds beyond ±4.

| Method | s | Prior | Wrong clear cases, dev | Wrong clear cases, test |
|---|---:|---|---:|---:|
| char_ngram_n4_aug | 0.05 | cold | 311 of 170,941 (0.182%) | 345 of 170,250 (0.203%) |
| char_ngram_n4_aug | 0.05 | s0 = 0.20, cap 2, keyboard's own decision | 311 of 170,941 (0.182%) | 345 of 170,250 (0.203%) |
| char_ngram_n4_aug | 0.20 | cold | 333 of 170,738 (0.195%) | 352 of 170,463 (0.206%) |
| char_ngram_n4_aug | 0.20 | s0 = 0.20, cap 2, keyboard's own decision | 333 of 170,738 (0.195%) | 352 of 170,463 (0.206%) |
| char_ngram_n4_aug | 0.20 | s0 = 0.05, cap 2, keyboard's own decision | 333 of 170,738 (0.195%) | 352 of 170,463 (0.206%) |
| char_ngram_n4_aug | 0.20 | s0 = 0.05, cap 3, keyboard's own decision | 708 of 170,738 (0.415%) | 756 of 170,463 (0.443%) |
| ensemble_top3 | 0.05 | cold | 182 of 184,288 (0.099%) | 236 of 183,140 (0.129%) |
| ensemble_top3 | 0.05 | s0 = 0.20, cap 2, keyboard's own decision | 182 of 184,288 (0.099%) | 236 of 183,140 (0.129%) |
| ensemble_top3 | 0.05 | s0 = 0.05, cap 3, keyboard's own decision | 171 of 184,288 (0.093%) | 259 of 183,140 (0.141%) |

- With b of 1.39 or less, the prior changes no clear-case decision, for any method, s or source.
- The wrong clear cases at b = 1.39 are streams the method scores wrong with high confidence. The prior is too small to move them.
- With b = 2.00, clear-case errors change only for ensemble_top3 at s = 0.02, by -21% to +4%.
- With b = 2.94 (s0 = 0.05 and cap 3 or 4), char_ngram_n4_aug at s = 0.20 makes about twice the clear-case errors of cold. A cap of 2 keeps them at the cold count.

#### One threshold for every switch rate

A real keyboard cannot know s, so it needs one threshold.
Here the threshold comes from the dev chains at s = 0.05 and runs at every s.

| Method | Prior | Measure | s = 0.02 | s = 0.05 | s = 0.10 | s = 0.20 |
|---|---|---|---:|---:|---:|---:|
| char_ngram_n4_aug | cold | English false switches | 1.00% / 1.25% | 0.96% / 1.18% | 1.05% / 1.23% | 1.02% / 1.23% |
| char_ngram_n4_aug | cold | Pinyin recall | 97.98% / 98.11% | 98.07% / 98.11% | 98.01% / 98.06% | 98.08% / 98.10% |
| char_ngram_n4_aug | s0 = 0.20, cap 2, own | English false switches | 0.87% / 0.93% | 1.00% / 1.02% | 1.27% / 1.27% | 1.93% / 1.61% |
| char_ngram_n4_aug | s0 = 0.20, cap 2, own | Pinyin recall | 99.15% / 98.98% | 99.09% / 98.93% | 98.79% / 98.79% | 98.51% / 98.43% |
| ensemble_top3 | cold | English false switches | 0.98% / 1.20% | 0.99% / 1.24% | 1.03% / 1.18% | 1.06% / 1.23% |
| ensemble_top3 | cold | Pinyin recall | 99.45% / 99.27% | 99.44% / 99.26% | 99.39% / 99.24% | 99.41% / 99.21% |
| ensemble_top3 | s0 = 0.20, cap 2, own | English false switches | 0.88% / 1.09% | 0.99% / 1.13% | 1.13% / 1.19% | 1.55% / 1.37% |
| ensemble_top3 | s0 = 0.20, cap 2, own | Pinyin recall | 99.77% / 99.70% | 99.76% / 99.67% | 99.69% / 99.65% | 99.65% / 99.55% |

The more often the language switches, the more English false switches the prior adds at a fixed threshold.
At s = 0.20, the rate reaches 1.4% to 1.9%.

### 2. Source of the previous language

With the keyboard's own decision as the previous language, one wrong decision pushes the prior the wrong way for the next sentence.
Errors then come in runs. The column "wrong after a wrong sentence" shows the effect.
s = 0.05 in both tables.

char_ngram_n4_aug

| Prior | b | Previous language | Pinyin recall | Wrong right after a switch | Wrong after a wrong sentence | Wrong after a right sentence | Chains with 3 wrong in a row | Longest wrong run |
|---|---:|---|---:|---:|---:|---:|---:|---:|
| s0 = 0.20, cap 1 | 1.00 | true | 99.0% / 98.9% | 4.5% / 3.8% | 0.8% / 1.4% | 0.98% / 1.05% | 0.01% / 0.00% | 3 / 2 |
| s0 = 0.20, cap 1 | 1.00 | keyboard's own | 99.0% / 98.8% | 4.6% / 3.9% | 4.5% / 4.3% | 0.96% / 1.08% | 0.05% / 0.00% | 5 / 2 |
| s0 = 0.20, cap 2 | 1.39 | true | 99.2% / 99.0% | 5.1% / 4.3% | 0.8% / 1.2% | 0.86% / 0.99% | 0.01% / 0.00% | 3 / 2 |
| s0 = 0.20, cap 2 | 1.39 | keyboard's own | 99.1% / 98.9% | 5.2% / 4.3% | 5.0% / 4.5% | 0.90% / 0.98% | 0.08% / 0.01% | 5 / 3 |
| s0 = 0.10, cap 2 | 2.00 | true | 99.4% / 99.2% | 7.1% / 7.0% | 0.7% / 0.6% | 0.77% / 0.89% | 0.01% / 0.00% | 3 / 2 |
| s0 = 0.10, cap 2 | 2.00 | keyboard's own | 99.3% / 99.1% | 7.1% / 6.5% | 6.0% / 6.6% | 0.76% / 0.86% | 0.07% / 0.05% | 5 / 3 |
| s0 = 0.05, cap 3 | 2.94 | true | 99.3% / 99.3% | 10.7% / 10.2% | 0.8% / 0.4% | 0.81% / 0.85% | 0.01% / 0.00% | 3 / 2 |
| s0 = 0.05, cap 3 | 2.94 | keyboard's own | 99.2% / 99.2% | 10.5% / 9.1% | 8.8% / 9.5% | 0.79% / 0.80% | 0.10% / 0.14% | 5 / 5 |

ensemble_top3

| Prior | b | Previous language | Pinyin recall | Wrong right after a switch | Wrong after a wrong sentence | Wrong after a right sentence | Chains with 3 wrong in a row | Longest wrong run |
|---|---:|---|---:|---:|---:|---:|---:|---:|
| s0 = 0.20, cap 1 | 1.00 | true | 99.7% / 99.6% | 1.7% / 1.6% | 0.5% / 1.2% | 0.61% / 0.80% | 0.00% / 0.00% | 2 / 2 |
| s0 = 0.20, cap 1 | 1.00 | keyboard's own | 99.7% / 99.6% | 1.7% / 1.6% | 1.6% / 1.9% | 0.60% / 0.80% | 0.00% / 0.00% | 2 / 2 |
| s0 = 0.20, cap 2 | 1.39 | true | 99.8% / 99.7% | 2.7% / 1.9% | 0.5% / 0.8% | 0.59% / 0.70% | 0.00% / 0.00% | 2 / 2 |
| s0 = 0.20, cap 2 | 1.39 | keyboard's own | 99.8% / 99.7% | 2.5% / 1.9% | 2.7% / 2.3% | 0.59% / 0.70% | 0.02% / 0.01% | 3 / 3 |
| s0 = 0.10, cap 2 | 2.00 | true | 99.8% / 99.8% | 4.1% / 3.6% | 0.4% / 0.9% | 0.57% / 0.63% | 0.00% / 0.00% | 2 / 2 |
| s0 = 0.10, cap 2 | 2.00 | keyboard's own | 99.8% / 99.7% | 3.6% / 3.5% | 5.1% / 5.1% | 0.55% / 0.63% | 0.05% / 0.02% | 3 / 3 |
| s0 = 0.05, cap 3 | 2.94 | true | 99.9% / 99.8% | 6.1% / 6.2% | 0.3% / 0.6% | 0.53% / 0.65% | 0.00% / 0.00% | 2 / 2 |
| s0 = 0.05, cap 3 | 2.94 | keyboard's own | 99.8% / 99.8% | 5.8% / 6.3% | 6.9% / 8.2% | 0.52% / 0.62% | 0.06% / 0.10% | 5 / 3 |

- With the true previous language, a wrong sentence is followed by a wrong one in 0.3% to 1.4% of cases. The error rate after a right sentence is about the same.
- With the keyboard's own decision, a wrong sentence is followed by a wrong one in 1.6% to 9.5% of cases. The bigger b, the higher that share.
- The cap sets b, so the cap sets the size of the runs. For s0 = 0.05, cap 1 gives 4.5% / 4.3% (char_ngram_n4_aug), and cap 3 gives 8.8% / 9.5%.
- With the recommended prior, the two sources differ by 0.1 percentage point or less over all sentences, because errors are rare.

### 3. Override scope

The simulated user taps the language key on every sentence the keyboard decides wrong.
One tap fixes that sentence.
So "sentences in the wrong language and not fixed" is 0 in every row, by the user model.
A lock tap is a tap on a sentence that the lock put in the wrong language, after the language switched back.
Every scope uses the true previous language for the prior, because every wrong sentence gets fixed.
Taps per 100 sentences:

char_ngram_n4_aug

| s | Prior | Scope | Taps | Taps for detector errors | Taps for lock errors |
|---:|---|---|---:|---:|---:|
| 0.05 | cold | sentence | 1.45 / 1.54 | 1.45 / 1.54 | 0.00 / 0.00 |
| 0.05 | cold | field | 1.88 / 1.95 | 1.26 / 1.33 | 0.62 / 0.62 |
| 0.05 | cold | timer, 3 sentences | 1.56 / 1.66 | 1.38 / 1.47 | 0.19 / 0.19 |
| 0.05 | cold | timer, 5 sentences | 1.65 / 1.73 | 1.34 / 1.43 | 0.31 / 0.30 |
| 0.05 | s0 = 0.20, cap 2 | sentence | 0.88 / 1.02 | 0.88 / 1.02 | 0.00 / 0.00 |
| 0.05 | s0 = 0.20, cap 2 | field | 1.22 / 1.35 | 0.81 / 0.92 | 0.41 / 0.43 |
| 0.05 | s0 = 0.20, cap 2 | timer, 3 sentences | 0.98 / 1.13 | 0.86 / 0.99 | 0.12 / 0.14 |
| 0.05 | s0 = 0.20, cap 2 | timer, 5 sentences | 1.04 / 1.19 | 0.84 / 0.97 | 0.20 / 0.22 |
| 0.10 | cold | sentence | 1.52 / 1.56 | 1.52 / 1.56 | 0.00 / 0.00 |
| 0.10 | cold | field | 2.62 / 2.71 | 1.32 / 1.36 | 1.31 / 1.36 |
| 0.10 | cold | timer, 3 sentences | 1.93 / 1.95 | 1.46 / 1.49 | 0.47 / 0.46 |
| 0.10 | cold | timer, 5 sentences | 2.18 / 2.22 | 1.42 / 1.45 | 0.76 / 0.78 |
| 0.10 | s0 = 0.20, cap 2 | sentence | 1.22 / 1.30 | 1.22 / 1.30 | 0.00 / 0.00 |
| 0.10 | s0 = 0.20, cap 2 | field | 2.20 / 2.30 | 1.09 / 1.15 | 1.10 / 1.15 |
| 0.10 | s0 = 0.20, cap 2 | timer, 3 sentences | 1.58 / 1.64 | 1.18 / 1.25 | 0.40 / 0.39 |
| 0.10 | s0 = 0.20, cap 2 | timer, 5 sentences | 1.78 / 1.89 | 1.15 / 1.22 | 0.63 / 0.67 |

ensemble_top3

| s | Prior | Scope | Taps | Taps for detector errors | Taps for lock errors |
|---:|---|---|---:|---:|---:|
| 0.05 | cold | sentence | 0.78 / 0.99 | 0.78 / 0.99 | 0.00 / 0.00 |
| 0.05 | cold | field | 1.11 / 1.32 | 0.73 / 0.90 | 0.38 / 0.42 |
| 0.05 | cold | timer, 3 sentences | 0.87 / 1.08 | 0.76 / 0.96 | 0.11 / 0.12 |
| 0.05 | cold | timer, 5 sentences | 0.95 / 1.14 | 0.75 / 0.94 | 0.20 / 0.20 |
| 0.05 | s0 = 0.20, cap 2 | sentence | 0.61 / 0.72 | 0.61 / 0.72 | 0.00 / 0.00 |
| 0.05 | s0 = 0.20, cap 2 | field | 0.88 / 0.97 | 0.57 / 0.67 | 0.31 / 0.31 |
| 0.05 | s0 = 0.20, cap 2 | timer, 3 sentences | 0.68 / 0.79 | 0.60 / 0.70 | 0.09 / 0.09 |
| 0.05 | s0 = 0.20, cap 2 | timer, 5 sentences | 0.74 / 0.84 | 0.59 / 0.70 | 0.16 / 0.14 |
| 0.10 | cold | sentence | 0.80 / 0.96 | 0.80 / 0.96 | 0.00 / 0.00 |
| 0.10 | cold | field | 1.44 / 1.74 | 0.74 / 0.89 | 0.69 / 0.85 |
| 0.10 | cold | timer, 3 sentences | 1.01 / 1.24 | 0.78 / 0.94 | 0.23 / 0.30 |
| 0.10 | cold | timer, 5 sentences | 1.14 / 1.42 | 0.77 / 0.92 | 0.37 / 0.50 |
| 0.10 | s0 = 0.20, cap 2 | sentence | 0.66 / 0.71 | 0.66 / 0.71 | 0.00 / 0.00 |
| 0.10 | s0 = 0.20, cap 2 | field | 1.19 / 1.30 | 0.61 / 0.66 | 0.58 / 0.64 |
| 0.10 | s0 = 0.20, cap 2 | timer, 3 sentences | 0.83 / 0.91 | 0.64 / 0.69 | 0.19 / 0.22 |
| 0.10 | s0 = 0.20, cap 2 | timer, 5 sentences | 0.94 / 1.05 | 0.63 / 0.68 | 0.31 / 0.37 |

- A lock saves a few detector errors. In every row, the lock errors cost more taps than the lock saves.
- The longer the lock, the more taps. The field lock costs the most: 27% to 84% more taps than the sentence scope, over all three methods.
- The prior and the sentence scope work together: the fixed sentence gives the prior the true language.

### 4. Second-space conversion offer

After the second space, the keyboard can offer a one-tap conversion of the first word.
The offer appears when the second-space p disagrees with the first-space decision:

- Decided English, and the second-space p is at least a threshold: offer Chinese.
- Decided Chinese, and the second-space p is at most a threshold: offer English.

Each threshold lets at most 1% of the correctly decided dev sentences that have a second space get an offer.
"Cold streams" uses the stream-level first-space decision at the scorer's 1% threshold.
"Prior chains" uses the recommended prior with the true previous language, and sets the offer thresholds on the dev chains.

| Method | Setting | English decided Chinese: caught of errors | Chinese decided English: caught of errors | Chinese errors with a second space | All errors caught | Wrong offers among right sentences with a second space |
|---|---|---|---|---|---|---|
| char_ngram_n4_aug | cold streams | 59 of 62 / 68 of 71 | 12 of 89 / 12 of 86 | 12 / 12 | 47.0% / 51.0% | 0.90% / 0.69% |
| char_ngram_n4_aug | prior chains, s = 0.05 | 965 of 996 / 997 of 1,039 | 181 of 762 / 180 of 993 | 181 / 180 | 65.2% / 57.9% | 0.91% / 0.76% |
| char_ngram_n4_aug | prior chains, s = 0.10 | 965 of 992 / 1,014 of 1,054 | 288 of 1,440 / 326 of 1,540 | 288 / 326 | 51.5% / 51.7% | 0.95% / 0.87% |
| ensemble_top3 | cold streams | 62 of 62 / 73 of 73 | 4 of 27 / 6 of 34 | 4 / 6 | 74.2% / 73.8% | 0.98% / 0.89% |
| ensemble_top3 | prior chains, s = 0.05 | 987 of 998 / 1,096 of 1,113 | 54 of 217 / 127 of 330 | 54 / 127 | 85.7% / 84.8% | 0.96% / 0.84% |
| ensemble_top3 | prior chains, s = 0.10 | 993 of 993 / 1,035 of 1,035 | 78 of 320 / 129 of 380 | 78 / 129 | 81.6% / 82.3% | 0.99% / 0.92% |
| lexicon_bayes | cold streams | 62 of 62 / 73 of 73 | 41 of 89 / 44 of 89 | 41 / 44 | 68.2% / 72.2% | 0.99% / 0.92% |
| lexicon_bayes | prior chains, s = 0.05 | 892 of 892 / 1,088 of 1,105 | 180 of 716 / 219 of 780 | 180 / 219 | 66.7% / 69.3% | 0.98% / 0.98% |
| lexicon_bayes | prior chains, s = 0.10 | 1,003 of 1,003 / 1,185 of 1,186 | 288 of 1,009 / 314 of 1,073 | 288 / 314 | 64.2% / 66.4% | 0.99% / 1.01% |

- English sentences wrongly decided as Chinese: the offer catches 95% to 100% of them. Every English stream has a second space.
- Chinese sentences wrongly decided as English: the offer catches every error that has a second space. Only zh_word_commit streams have one.
- zh_clause, zh_clause_slip and zh_initials streams end at their only space. The offer cannot reach their errors, and those streams hold most of the Chinese errors.
- The scorer's second-space Pinyin recall of 99.9% (char_ngram_n4_aug, 1% target) comes mostly from the same fact.
- For a stream with one space, the second-space position is the first space. The higher recall there comes from a lower threshold, because English is easier to spot after two words.

## Limits

- Chains draw streams with replacement, so a stream can appear many times. The rates still weight each stream equally.
- The language of each sentence follows a simple switch chance. Real switching may come in bursts, for example a reply to a Chinese message.
- One chain stands for one text field. Real fields hold a few words to many sentences.
- The simulated user taps on every wrong sentence and taps at once. A real user may fix the language late, after the first word is committed.
- The benchmark has one space per Chinese clause. A Chinese sentence of several clauses would give the offer more chances.
- Per-s thresholds assume the keyboard knows s. The one-threshold table shows the cost when the keyboard does not.

## Files

| Path | Content |
| --- | --- |
| `load.py` | Reads the first-space and second-space p of a method for one half. |
| `study.py` | Calibration, chains, priors, thresholds, overrides, offers. Writes `results.json` (both halves) or `results.dev.json` (dev only). |
| `check_study.py` | Checks of the parts, on dev data. |
| `tables.py` | Prints every row of a results file as Markdown tables. |
| `readme_tables.py` | Prints the tables of this README from `results.json`. |
| `results.json` | Every number of the final run, with the settings and seeds. |

## Commands

Run from the worktree root, `D:\Github\iphone-duo-keyboard\build\worktrees\auto-lang`.
The study needs the prediction files of the three methods for both halves.

```
PYTHONUTF8=1 uv run --with numpy python scripts/auto-language/context/check_study.py
PYTHONUTF8=1 uv run --with numpy python scripts/auto-language/context/study.py --split dev
PYTHONUTF8=1 uv run --with numpy python scripts/auto-language/context/study.py --split both
PYTHONUTF8=1 uv run --with numpy python scripts/auto-language/context/readme_tables.py
```

`--split dev --explore` runs questions 1 and 2 on dev only, without the choice of prior.
