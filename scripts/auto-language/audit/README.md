# Audit scripts

These scripts check the benchmark numbers from outside the harness. Run every command from the worktree root, `D:\Github\iphone-duo-keyboard\build\worktrees\auto-lang`. Every script writes only inside this folder or a temporary folder. None of them writes to `predictions/` or `results/`.

| Script | What it does | Command |
| --- | --- | --- |
| `recount.py` | Recounts AUC, recall, false switches, k=3 and the two-step policy from the prediction files and cases, without score.py or benchmark.py. Compares each number with `results/<method>.json` and with the authors' written claims. Writes `recount_output.json`. | `PYTHONUTF8=1 uv run --with numpy --with scikit-learn python scripts/auto-language/audit/recount.py` |
| `negative_control.py` | Changes one test prediction in a temporary copy and checks that `recount.py` reports the change. | `PYTHONUTF8=1 uv run --with numpy python scripts/auto-language/audit/negative_control.py` |
| `leakage.py` | Sources and text shared by the two halves, first words shared by the two halves, and the rates of the best variants on shared and new first words. | `PYTHONUTF8=1 uv run --with numpy python scripts/auto-language/audit/leakage.py` |
| `scorer_checks.py` | Probes score.py for k, first-space, tie, policy and language-group faults. Imports score.py on purpose. | `PYTHONUTF8=1 uv run --with numpy python scripts/auto-language/audit/scorer_checks.py` |
| `reproduce.py` | Fits a fresh detector on dev, calls it in shuffled order on a sample of streams, and compares with the shipped prediction file. | see the script's docstring; `detectors.discriminative:DiscriminativeGBDTLexicon` needs `--with scipy --with scikit-learn --with lightgbm` |
| `engine_sample.sh`, `engine_sample_compare.py` | Reruns the engine_native feature program in WSL on every 200th test segment and compares with the stored feature table. | `MSYS_NO_PATHCONV=1 wsl.exe -d Ubuntu -- bash /mnt/d/Github/iphone-duo-keyboard/build/worktrees/auto-lang/scripts/auto-language/audit/engine_sample.sh /mnt/c/<temporary folder>`, then `PYTHONUTF8=1 uv run python scripts/auto-language/audit/engine_sample_compare.py C:/<temporary folder>` |
| `matched_rate.py` | Diagnostic: the recall of the best variants when every method gets the same test false-switch rate, with a paired bootstrap. | `PYTHONUTF8=1 uv run --with numpy python scripts/auto-language/audit/matched_rate.py` |

`recount.py` must run before `scorer_checks.py`, `reproduce.py` and `matched_rate.py`, because they read `recount_output.json`.
