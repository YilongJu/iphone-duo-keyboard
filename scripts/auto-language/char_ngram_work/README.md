# char_ngram work files

These files belong to the char_ngram detector family. The detector itself is `../detectors/char_ngram.py`.
Run every command from the worktree root, `D:\Github\iphone-duo-keyboard\build\worktrees\auto-lang`.

## Files

| File | What it does |
| --- | --- |
| `tune.py` | Tunes settings on dev with grouped 4-fold cross-validation. Writes `tuning/<config>.json` and `tuning/<config>.oof.npz`. |
| `run_crossfit.py` | Writes the prediction files of a variant that trains on dev streams. Dev scores are out-of-fold. Test scores come from one model fit on all dev. |
| `check_char_ngram.py` | Checks that distributions sum to 1 after training and pruning, that the model file decodes to the same tables, and that incremental scores equal scores from scratch. |
| `errors.py` | Prints the dev errors of one tuned configuration at the first-space 1% threshold. |
| `headlines.py` | Prints the headline numbers of every `results/char_ngram*.json`. |
| `logs/` | Logs of the final prediction and scoring runs. |
| `.gitignore` | Keeps the large `tuning/*.oof.npz` files out of git. |

## Why run_crossfit.py exists

`score.py` sets every threshold on the dev scores of a detector.
A model trained on dev streams scores those streams in-sample, so its dev thresholds are too low for unseen text.
`run_crossfit.py` splits dev into 4 folds by source, the same folds as `tune.py`.
A model fit on the other 3 folds scores each fold.
The meta files of these runs name `char_ngram_work/run_crossfit.py` in `written_by` and describe the dev scores in `dev_scores`.

`char_ngram_n4_aug_insample` is the same model as `char_ngram_n4_aug`, run with `run_detector.py`.
Its dev scores are in-sample. The variant stays in the results to show the effect of in-sample thresholds on the test half.

## Final variants

| Name | Class in `detectors/char_ngram.py` | Runner |
| --- | --- | --- |
| char_ngram_dev_n3 | CharNgramDevN3 | `run_crossfit.py` |
| char_ngram_ext_n5 | CharNgramExtN5 | `run_detector.py` (the variant uses no dev stream) |
| char_ngram_n4 | CharNgramN4 | `run_crossfit.py` |
| char_ngram_n4_aug | CharNgramN4Aug | `run_crossfit.py` |
| char_ngram_n5_aug | CharNgramN5Aug | `run_crossfit.py` |
| char_ngram_n4_aug_insample | CharNgramN4AugInSample | `run_detector.py` |

## Commands

```
PYTHONUTF8=1 uv run --with numpy python scripts/auto-language/char_ngram_work/check_char_ngram.py
PYTHONUTF8=1 uv run --with numpy --with wordfreq python scripts/auto-language/char_ngram_work/tune.py --configs mixpy50k_n4_p1e-6_aug2 --folds 4 --workers 4 --transfer
PYTHONUTF8=1 uv run --with numpy python scripts/auto-language/char_ngram_work/errors.py mixpy50k_n4_p1e-6_aug2
PYTHONUTF8=1 uv run --with numpy --with wordfreq python scripts/auto-language/char_ngram_work/run_crossfit.py detectors.char_ngram:CharNgramN4Aug --split both
PYTHONUTF8=1 uv run --with numpy --with wordfreq python scripts/auto-language/run_detector.py detectors.char_ngram:CharNgramExtN5 --split both
PYTHONUTF8=1 uv run --with numpy python scripts/auto-language/score.py --split both char_ngram_n4_aug
PYTHONUTF8=1 uv run python scripts/auto-language/char_ngram_work/headlines.py
```

`tune.py` config names describe the training text: `dev` uses dev streams only, `ext` uses external text only, `mixpy<size>` adds that many dictionary pseudo-clauses to the Pinyin model.
The suffix `_n<order>` gives the order, `_p<threshold>` the pruning threshold, `_aug<copies>` the slipped copies per clean dev stream.
`tuning/mixpy50k_n4_p1e-6_aug2.json` holds the settings of `char_ngram_n4_aug`.
