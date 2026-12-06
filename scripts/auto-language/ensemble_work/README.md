# Ensemble work files

These files belong to the ensemble step of the auto language benchmark. The detector itself is `../detectors/ensemble.py`.
Run every command from the worktree root, `D:\Github\iphone-duo-keyboard\build\worktrees\auto-lang`.

## Terms

| Term | Meaning |
| --- | --- |
| stack | A logistic model that takes the log odds of two or three base detectors at one prefix and gives one p. |
| closed model, open model | The stack has one model for a prefix that ends with a space, and one for any other prefix. |
| sticky feature | The highest log odds of a base detector over the prefix and every shorter prefix. |
| out-of-fold number | The p of a dev stream from a stack that did not train on that stream. Dev is split into 5 folds by `crc32(source) % 5`. |

## Files

| File | What it does |
| --- | --- |
| `common.py` | Paths, case loading, base prediction files as `score.Half` tables, the hard groups. |
| `ranking.py` | Ranks every method in `results/` on the test half by the two-step policy. Writes `out/ranking_test.tsv`. |
| `hard_cases.py` | Per hard group: dev and test rates of the chosen methods, dev error examples, and how the errors overlap. |
| `common_words.py` | For the most frequent first words of two hard groups: how far each method puts them from the switch. |
| `bootstrap.py` | Paired bootstrap of dev numbers by source, against one reference method. |
| `check_ensemble.py` | Recomputes ensemble p from the base files and the stored weights, with a negative control. |
| `out/` | Tables (`.tsv`) and the logs of every run. |

## Rule for reading the test half

The test half is read only for a variant whose two-step Pinyin recall on dev beats the best single method on dev (`discriminative_gbdt_lex`), with a paired bootstrap 95% interval above zero.
`ensemble_cn_sticky` and `ensemble_cn_rules` did not meet the rule, so they have no test files.
The other six variants were scored on test in one `score.py --split both` run.

## Commands

```
PYTHONUTF8=1 uv run --with numpy --with scikit-learn python scripts/auto-language/detectors/ensemble.py --split dev
PYTHONUTF8=1 uv run --with numpy python scripts/auto-language/score.py --split dev ensemble_top3
PYTHONUTF8=1 uv run --with numpy python scripts/auto-language/ensemble_work/bootstrap.py discriminative_gbdt_lex ensemble_top3
PYTHONUTF8=1 uv run --with numpy --with scikit-learn python scripts/auto-language/detectors/ensemble.py --split both ensemble_top3
PYTHONUTF8=1 uv run --with numpy python scripts/auto-language/score.py --split both ensemble_top3
PYTHONUTF8=1 uv run --with numpy python scripts/auto-language/ensemble_work/check_ensemble.py ensemble_top3
PYTHONUTF8=1 uv run --with numpy python scripts/auto-language/ensemble_work/ranking.py
PYTHONUTF8=1 uv run --with numpy python scripts/auto-language/ensemble_work/hard_cases.py
PYTHONUTF8=1 uv run --with numpy python scripts/auto-language/ensemble_work/common_words.py char_ngram_n4_aug ensemble_top3
```
