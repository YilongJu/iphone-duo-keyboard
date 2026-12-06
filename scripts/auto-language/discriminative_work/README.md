# Discriminative detectors: tuning and cross-fitted runs

This folder holds the tuning scripts of the detector family "discriminative" (`detectors/discriminative.py`).
Every script reads the dev half only, except `run_crossfit.py --split both`.

## Terms

| Term | Meaning |
| --- | --- |
| out-of-fold number | The p of a dev stream from a model that did not train on that stream. Dev is split into 5 folds by a fixed hash of the source (`tune_common.fold_of`). |
| cross-fitted dev file | A dev prediction file made of out-of-fold numbers. |
| in-sample number | The p of a dev stream from a model that trained on that stream. |

## Why the final runs use `run_crossfit.py`

`score.py` sets every threshold on the dev prediction file.
`run_detector.py` fits a detector on all of dev and then scores the same dev streams.
A trained model gives its own training streams lower p than streams it has not seen.
So the threshold set on in-sample numbers is too low for new streams.

Measured on dev for the logistic regression: the in-sample first-space threshold for the 1% target lets 4.1% of out-of-fold English streams switch.
For the GRU the share is 3.6%.

`run_crossfit.py` writes the dev file from out-of-fold numbers and the test file from one model fitted on all of dev.
The test numbers depend only on the prefix and that one model.
On dev, one prefix can get different numbers in different streams, because different fold models score them.
That departs from the rule in `detectors/base.py` that the same prefix always gets the same number.
The departure is the purpose of cross-fitting: it lets the dev threshold see how the model scores streams it has not seen.

## Files

| File | Content |
| --- | --- |
| `analyze_dev.py` | First-segment counts per language on dev, and the in-sample upper bound of a first-segment lookup. |
| `check_featurizer.py` | Checks that the training features equal the features `p_chinese()` computes, and compares `min_skips()` with the parser. |
| `tune_common.py` | Folds, out-of-fold scoring with the functions of `score.py`, the headline line, saving out-of-fold numbers. |
| `tune_lr.py`, `tune_gbdt.py`, `tune_gru.py` | Out-of-fold tuning of the three variants. `--dump <tag>` saves the numbers to `oof/<tag>_<index>.pkl`. |
| `analyze_oof.py` | The English streams that switch and the Chinese streams that do not, at the 1% first-space threshold. |
| `bootstrap.py` | Paired bootstrap interval of first-space recall at the 1% target, for several saved runs. |
| `run_crossfit.py` | Writes the cross-fitted dev file and the test file of one detector. |
| `check_inference.py` | Checks that `p_chinese()` of the tree model and the GRU equals the batch paths of the tuning scripts. |
| `time_gbdt_call.py` | Times LightGBM's own `predict()` on one sparse row. The result (2 to 34 ms per call) is why `CompiledTrees` walks the trees in numpy. |
| `log_*.txt` | Output of the tuning runs, the final runs (`log_final_*.txt`) and the final scoring (`log_score_both.txt`). |
| `.gitignore` | Keeps `oof/` out of git. |

## Commands

Run every command from the worktree root, `D:\Github\iphone-duo-keyboard\build\worktrees\auto-lang`.

```
PYTHONUTF8=1 uv run --with numpy --with scipy --with scikit-learn python scripts/auto-language/discriminative_work/tune_lr.py --grid base
PYTHONUTF8=1 uv run --with numpy --with scipy --with scikit-learn --with lightgbm python scripts/auto-language/discriminative_work/tune_gbdt.py --configs '[{}]'
PYTHONUTF8=1 uv run --with numpy --with scipy --with torch python scripts/auto-language/discriminative_work/tune_gru.py --configs '[{}]'
PYTHONUTF8=1 uv run --with numpy --with scipy --with scikit-learn --with lightgbm --with torch python scripts/auto-language/discriminative_work/run_crossfit.py detectors.discriminative:DiscriminativeGBDT --split dev
PYTHONUTF8=1 uv run --with numpy python scripts/auto-language/score.py --split dev discriminative_gbdt
```
