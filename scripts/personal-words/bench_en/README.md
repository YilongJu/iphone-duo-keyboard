# English benchmark of the personal store

This folder holds the English harness of the benchmark in `docs/personal-word-counts-design.md`,
section "Benchmark". A simulated person types the noisy version of each per-person English stream
(`hn`, `blogs`). The keyboard corrects each word. The personal store learns after each sentence.
The harness measures the word error rate and the prediction strip with and without the store.

## Glossary

| Term | Meaning |
| --- | --- |
| stream | One person's sentences in time order: `build/personal-words/streams/<corpus>/<split>/<person>.jsonl` (`scripts/personal-words/data/README.md`). |
| token | A run of text between two spaces of a clean sentence. The typed token is the same run with each word replaced by its typed (noisy) form. |
| reading | One candidate text that `duo_english_readings` gives for a typed span. |
| pool | All readings of one span, at most `READING_POOL` (512), before the engine cuts the list to 8. |
| cover | The readings of a span that have model numbers in the precompute: the first 12 of the pool by score, plus the list of 8. |
| personal part | The sum of the personal values that the engine adds along one reading (`duo_reading.personal`). |
| stage A | The precompute without a personal table, then a replay in pure Python that adds the personal part. |
| stage B | The same simulation with the real engine and the personal table set through `personal_engine.py`. |
| baseline | The setting with no store. Harm and gain count words against it. |

## Simulation

- The person types each sentence token by token. The text before a token is the intended text of the post so far. The person fixes every wrong word before going on.
- Each token goes through `rerank.type_case`, the Python copy of `correctLastWord`, with `PreferredCapitals` on, as `harness_trace.py` runs it. The filters `keeping_typed_words` and `keeping_new_words` run inside `type_case`.
- The chooser is `rerank.choose` with `rerank.KEYBOARD_RULE`: weight 1.5, margins 1, 4, 2 and 12 (to a typed unknown word), space-after term, apostrophe step 0.5 with the stock prompt. The prompt format is `harness_trace.PROMPT_FORMAT` ("typed"). A setting can add `personal_weight * p` to each reading's score, where `p` is the personal part.
- Two-word spans: after a token that came out right, the case holds the token before and the token. The token before is held as typed, so its own read is not repeated. When the keyboard reads only the token alone, the simulation types the token alone after the right text instead. After a wrong token there is no two-word span, because a fix by hand ends the keyboard's memory of the last word.
- A word is right when its final text equals the clean word, ignoring letter case. A two-word read that changes a right word before it makes that word wrong.
- After each sentence the store learns each clean word in order, with the word before in the sentence as the previous word, and settles at once:
  - `typed_increment`: the word was typed right and stayed right.
  - `corrected_increment`: the word was slipped and the keyboard fixed it.
  - `pick_increment`: the final word was wrong, so the person fixed it.
- The personal table holds the English word numbers from `word_number(ENGLISH, word, None)`. A value comes from `store.word_value` with `duo_word_log_probability` as the background. A pair value comes from `store.pair_value`. The word of each pair is also in the table, at 0 when it has no value.
- The strip: for each word longer than j letters (j = 1, 2), `duo_predict_english` with the word before and the first j typed letters. A hit is the intended word among the first 3 or 6 predicted words. The saved keystrokes of a word are `len(word) - j` for the smallest j with a hit. The rate divides by the letters plus one space of every word.

## Metrics

Each metric is given per person and pooled over persons.

| Metric | Definition |
| --- | --- |
| word error rate | wrong final words / words |
| false correction rate | wrong final words among words typed right / words typed right |
| slip fix rate | right final words among slipped words / slipped words |
| repeat error rate | wrong final words among occurrences of a word that was already wrong earlier for the same person / those occurrences |
| `strip_kKjJ` | share of words with the intended word in the first K predicted words after J typed letters |
| `strip_saved_kK` | saved keystrokes with a strip of K words / all keystrokes |
| harm, gain | words right in the baseline and wrong in the setting, and the reverse |

## What stage A emulates

Stage A replays from readings that the engine gave without a table. It adds the personal part
in Python and rebuilds what `duo_english_readings` would return.

It emulates:

- the personal part of every pool reading in mode 1: word value plus pair value per word, with the word before the span for the first word. A word outside the lexicon adds 0 and leaves no word before the next one.
- the score of the text as typed with its personal part.
- the engine's choice: the best search reading by score plus personal part. The search readings are the main read, the shifted spaces at their cost, and the last letter read as a comma. The choice must gain at least `margin_known` (5) when every typed word is known, otherwise `margin_unknown` (0), and more than 0. The apostrophe readings are left out of the choice, as in `correct_english`.
- the sort and the cut to 8, which keeps the text as typed and the choice.
- the strip: the precompute keeps the first 50 predicted words per call. The replay adds `prediction_weight` times the change. It counts a call as `strip_unsure` when a store word below the cut could still reach the first 6.

It cannot emulate:

- readings that the search drops without a table and keeps with one. The beam holds other states once the values change the scores. Stage B shows how often this changes a word.
- which word of a spelling with several words wins (`best_word` with personal values).
- mode 2 (interpolate). The change there depends on each word's log probability in context, and a reading does not expose it. The replay stops on such a setting.
- a reading that rises from below the cover into the list of 8. The replay drops it and counts `cover_misses`.

The precompute checks its own rebuild: with every value 0, the rebuilt list and choice must equal the engine's. The counts `list_mismatches` and `choice_mismatches` in `state.json` give the result.

## Files

| File | What it does |
| --- | --- |
| `sim.py` | Streams, tokens, the simulation, the two engine back ends, the model views, the chooser and the metrics. |
| `precompute.py` | Stage A precompute: engine readings, model numbers, predicted words and the lexicon map per person. |
| `replay.py` | Stage A replay over a settings file. |
| `validate.py` | Stage B for one person and one setting, and the word-by-word comparison with stage A. |
| `repair_strip.py` | The strip cache with the previous word, per person, in `strip/<corpus>/<split>/<person>.json`. Engine only, about 3 s per person. |
| `sweep.py` | Stage A replay of every finished person over a settings grid, with the paired test against the baseline. |
| `make_grid.py` | Writes a settings grid with every field written out: `pilot` and `dev`. |
| `settings/pilot.jsonl`, `settings/dev.jsonl` | The pilot grid (36 lines) and the grid for the full development sweep (52 lines). |
| `settings/first.jsonl` | The baseline and three settings: mdi gamma 1 mu 100, count gamma 1 kappa 1, count gamma 0.5 kappa 1. |
| `env.sh` | Paths in WSL: `lm_score`, its libraries and the model file. |
| `run_precompute.sh` | Starts the precompute as two detached jobs (hn, blogs), each dev then test. |
| `pause_job.sh` | Pauses or resumes one precompute job, to free threads for a short run. |

## Settings file

One JSON object per line:

```
{"name": "baseline", "store": null}
{"name": "count g1 k1", "store": {"mode": "count", "gamma": 1.0, "kappa": 1.0}, "personal_weight": 0.0, "prediction_weight": 1.0}
```

- `store`: fields of `store.Settings` in `scripts/personal-words/store/store.py`. A field left out keeps the value there (for example `half_life` 2000, `min_uses` 2, `cap` 5, `gamma_pair` 1, `kappa_pair` 1, the increments 1, 0.5 and 1).
- `personal_weight`: the `personalWeight` of the re-ranking rule. Default 0.
- `prediction_weight`: `personal_prediction_weight` of the engine for the strip. Default 1.
- A line named `baseline` with `store` null is required.

## Sweep

`sweep.py` takes a strict settings file. Each line other than the baseline gives every field of
`store.Settings` under `store`, and both `personal_weight` and `prediction_weight`. A line with a
field left out stops the run, so a placeholder value of `store.Settings` never enters a result
unseen. `make_grid.py` writes such files.

The dimensions of a setting:

| Field | Where | What it changes in English |
| --- | --- | --- |
| `mode` | store | `count` or `mdi` (stage A refuses `interpolate`) |
| `gamma`, `kappa` | store | word value in mode count: `gamma * ln(1 + d / kappa)` |
| `gamma`, `mu` | store | word value in mode mdi: `gamma * ln(1 + d / (mu * P_bg))` |
| `gamma_pair`, `kappa_pair` | store | pair value after the word before: `gamma_pair * ln(1 + dp / kappa_pair)` |
| `half_life` | store | decay in counted words, 0 for no decay |
| `min_uses` | store | uses before an entry gets a value |
| `cap` | store | largest word or pair value |
| `typed_increment`, `corrected_increment`, `pick_increment` | store | the increment per word, by how the word came out |
| `capacity`, `default_increment`, `lambda`, `beta` | store | written out, no effect in English stage A (capacity is far above one person's words) |
| `personal_weight` | top | `personalWeight` of the re-ranking rule |
| `prediction_weight` | top | `personal_prediction_weight` of the strip |

The report gives, per corpus split and pooled over all persons: the word error rate, false
corrections, slips fixed, repeat errors, harm and gain against the baseline, the strip hit rates
(first 3 and first 6 words after 1 and 2 letters) and the saved keystrokes with the strip after 1
letter only and after 1 or 2 letters. Rates come from the summed counts.

The test against the baseline, per metric: the per-person differences, the persons that improve
and that get worse with the exact sign test, and a paired bootstrap 95% interval over persons. With
`--sentence-bootstrap N` it also gives a paired bootstrap over the sentences inside each person,
which shows the noise of the text in hand while there are few persons. The flag `strip_unsure`
marks a setting where more than 1% of the strip calls are unsure in stage A (the cut of 50
predicted words in "What stage A emulates"). Its strip numbers need stage B.

```bash
python3 make_grid.py dev settings/dev.jsonl
nice -n 19 python3 repair_strip.py hn/dev blogs/dev
nice -n 19 python3 sweep.py --settings settings/dev.jsonl --name dev --workers 2 hn/dev blogs/dev
```

The run writes `results/sweep-<name>.json` and `results/sweep-<name>.md`. One person and one
setting take 6 to 9 s while the precompute workers run (pilot: 36 settings, 232 s and 312 s per person).

## Commands

Run every command in WSL from this folder, after `source <(tr -d '\r' < env.sh)`. Build the shim
first with `scripts/personal-words/engine/build_shim.sh`.

```bash
# Start (or resume) the precompute from Windows, detached:
#   Start-Process -WindowStyle Hidden wsl.exe -ArgumentList '-d','Ubuntu','--','bash','/mnt/d/Github/iphone-duo-keyboard/scripts/personal-words/bench_en/run_precompute.sh'
# Logs: build/personal-words/bench_en/logs/{hn,blogs,launcher}.log; per split: precompute/<corpus>/<split>/state.json.

# Strip cache with the previous word for the persons finished so far (run before every replay or sweep).
nice -n 19 python3 repair_strip.py hn/dev blogs/dev

# Stage A replay of the persons finished so far.
nice -n 19 python3 replay.py --settings settings/first.jsonl --out "$OUT/results/first.json" hn/dev blogs/dev

# Stage B for one person and one setting. Pause one job first, because the live model takes a thread.
bash pause_job.sh STOP blogs
nice -n 19 python3 validate.py --settings settings/first.jsonl --setting "count g1 k1" \
    --person hn/dev/<person> --live-threads 1 --lm "$LM_SCORE" --model "$LM_MODEL" --out "$OUT/results/agree.json"
bash pause_job.sh CONT blogs
```

`replay.py` also runs on Windows with `uv run --no-project python -X utf8 replay.py ...`. It uses
only the standard library.

## Outputs

All outputs are in `build/personal-words/bench_en/`, which git does not track:

- `precompute/<corpus>/<split>/<person>.json`: the engine entries, model numbers, stock numbers, predicted words, lexicon map and timing of one person.
- `strip/<corpus>/<split>/<person>.json`: the strip cache of one person from `repair_strip.py`: the predicted words per (previous word, first letters) and the lexicon entries of those words. `replay.py` and `sweep.py` read the strip only from here and stop when a person's file is missing, because precompute files written before the fix of `sim.strip_previous_word` hold strip keys with an empty previous word.
- `results/*.json`: replay and agreement reports.
- `logs/`: job logs and the stderr of `lm_score`.

## Speed

Measured on the first hn dev person (5,094 words, i9-13900K in WSL, nice 19, `lm_score` on 2 threads):

| Step | Time |
| --- | --- |
| precompute, whole | 2,443 s, 0.48 s per word |
| precompute, model | 2,065 s for 8,366 requests, 247 ms per request |
| precompute, engine | 375 s for 7,540 spans (3 engine calls each), 50 ms per span |
| replay, 4 settings | 10.9 s for 20,376 typed words, 0.53 ms per word |
| stage B, count g1 k1, live model on 1 thread | 1,341 s, 0.26 s per word (2,936 live model requests) |

The model dominates the precompute. `lm_score` reads the whole window of up to 96 tokens for
each request, and a token needs about 1.6 requests. The keyboard's own scorer reads with cache
reuse (`DUO_LM_REUSE_ANCHOR`, two slots). `scripts/lm-keyboard/scorer_cli.c` runs that scorer with
the request format of `lm_score` and would cut this time. Its numbers depend on the order of the
requests, so a switch needs its own agreement check first.
