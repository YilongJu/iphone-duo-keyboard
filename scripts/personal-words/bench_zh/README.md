# Chinese benchmark of the personal word counts

These scripts measure how the personal store of `docs/personal-word-counts-design.md` changes the
first Pinyin candidate, on the per-person Chinese streams (`zhihu`, `v2ex`) of
`scripts/personal-words/data/README.md`. All generated data goes to
`build/personal-words/bench_zh/` (not tracked).

## Glossary

| Term | Meaning |
| --- | --- |
| unit | One line of kind `zh` in a stream file that is not `skip`: up to 12 Chinese characters, with clean Pinyin letters. |
| step | One candidate list of a unit. Step 0 reads all the letters. After a pick, the next step reads the letters that are left. |
| first candidate | The candidate that the space bar commits. |
| pick | A tap on a candidate that is not the first candidate. |
| right start | A candidate whose text begins the rest of the intended text and that covers exactly the letters of those characters. |
| old memory | `PinyinEngine.learnedWords`: the last 4 picks per typed letters. Its words lead the list. |
| store | The personal store (`scripts/personal-words/store/store.py`, the Python copy of `Shared/PersonalWords.swift`). |
| personal table | The word numbers and word pairs with their values, built from the store, that the engine adds to the log probabilities. |
| personal part | `p`: the sum of the changes that the personal values make to the words of one reading. |
| deep list | The readings of `duo_pinyin_readings` with 32 readings and 16 per end, where the keyboard asks for 8 and 4. |
| setting | One entry of a settings file: the store settings, or no store, plus the switches below. |
| fixed word | A word of the intended text where the first candidate showed other characters (or none) at the word's place. The keyboard knows this too: it showed the first candidate and saw the committed text. |
| short word | A word with fewer characters than `min_chars`. |

## Files

| File | What it does |
| --- | --- |
| `build_tools.sh` | Builds `libpersonal_shim.so` (the engine of the working tree) and `zh_predict_cli` (the keyboard's model scorer) into `$HOME/pw-bench-zh` in WSL. |
| `common.py` | Stream reading, the model context, the tokenizer, the model process, the right-start rule. |
| `precompute.py` | Stage A precompute. |
| `run_precompute.sh` | Starts the precompute detached and stays attached until it ends. |
| `pause_precompute.sh` | Pauses (`STOP`) or continues (`CONT`) the precompute, so a stage B run can use its threads. |
| `simulate.py` | The simulated person and the keyboard rules that both stages share, the settings file reader and the metrics. |
| `replay.py` | Stage A replay over a settings file. |
| `stage_b.py` | Stage B with the real engine, and the check of stage A against stage B. |
| `sweep.py` | Stage A over a settings grid, with a paired bootstrap over persons against the baseline. |
| `run_light.sh` | Runs one of these scripts in WSL at nice 19 with 1 thread. |
| `settings/*.json` | Settings files. |

## Commands

In WSL, after `bash .../bench_zh/build_tools.sh`:

```
# Start or resume the precompute (from Windows, so it outlives the shell):
Start-Process -WindowStyle Hidden wsl.exe -ArgumentList '-d','Ubuntu','--','bash','/mnt/d/Github/iphone-duo-keyboard/scripts/personal-words/bench_zh/run_precompute.sh','dev,test'

# Stage A replay over every person whose precompute is complete (runs on Windows too):
uv run --no-project python -I -X utf8 scripts/personal-words/bench_zh/replay.py scripts/personal-words/bench_zh/settings/first.json --corpora zhihu,v2ex --split dev

# Stage A sweep with the paired test (from Windows; nice 19, 1 thread):
MSYS_NO_PATHCONV=1 wsl -d Ubuntu -- bash /mnt/d/Github/iphone-duo-keyboard/scripts/personal-words/bench_zh/run_light.sh sweep.py settings/dev-sweep.json --split dev [--partial]

# Stage B for one person, with the check against stage A:
nice -n 19 python3 -u stage_b.py settings/first.json --corpus zhihu --split dev --person ID --settings-names baseline,mdi-g1-mu100 --compare
```

Progress of the precompute: `build/personal-words/bench_zh/pre/log.txt` and `pre/state.json`
(units done and seconds per person). A rerun of `run_precompute.sh` resumes after the last
complete line of each person file; while a run is alive it only waits.

## The simulated person

Each person's units run in stream order, test then train:

1. The context of the model is the text before the unit in its post, with English units and marks,
   as `textBeforeCursor` holds it in a new text field; the scorer keeps the last 96 ids. The
   person fixes every error before going on, so this text is the intended text.
2. The person types the letters of the unit. The first candidate is the old memory's first word for
   these exact letters when the setting has the old memory and it holds them. Otherwise the
   keyboard takes 8 readings (4 per end), and the model rule `c = e + 0.5 l + personal_weight * p`
   picks one: the model's best reading leads only when its `c` beats the `c` of reading 0. The
   engine score `e` already holds `p`.
3. When the first candidate is wrong, the person picks the candidate with the longest right start
   from the old memory's words, the 8 readings and the single words of `duo_convert_pinyin`, and
   goes on with the letters that are left. Each such tap is one pick. When no candidate gives a
   right start, the unit counts as a failure and the person commits the intended text.
4. The old memory learns as the keyboard does: on every commit of a candidate (also candidate 0 by
   space), and on the joined phrase when several picks empty the letters.
5. After the unit, the store learns the words of `duo_pinyin_segment(letters, text)` with
   `default_increment` when the first candidate was right and `pick_increment` otherwise
   (`count_first` and `increment_by` change this). The previous word is the last word of the previous unit, unless a mark that ends a sentence
   (`。！？!?.…` or a line break), an English unit, a skipped unit or a new post came between.
   The store settles at once.
6. The personal table takes the store's values by word number (`duo_word_number` through the
   segment), with `duo_word_log_probability` as the background of mode mdi. After each unit the
   entries of that unit get new values; every `rebuild_every` units every entry does, because
   decay changes every value a little at each tick. The table rules (`min_fixes`, `min_chars`,
   `short_scale`, `short_fixed_full`) then remove or scale word values. Pair values pass unchanged.

## Settings file

```json
{
 "baseline": "baseline",
 "defaults": {"old_memory": true, "personal_weight": 0.0, "rebuild_every": 200, "use_previous": false,
              "count_first": true, "increment_by": "unit", "min_chars": 1, "short_scale": 1.0,
              "short_fixed_full": false, "min_fixes": 0, "pairs_across_units": false,
              "store": {every field of store.Settings}},
 "settings": [
  {"name": "baseline", "store": null},
  {"name": "mdi-g1-mu100", "old_memory": false, "store": {"mode": "mdi", "gamma": 1.0, "mu": 100.0}}
 ]
}
```

- A setting takes the defaults and overrides them. `"store": null` turns the store off; a store
  object overrides `defaults.store`. Every field must be given in the file: the harness adds no
  value of its own and stops on a missing or unknown field.
- `use_previous` (stage B only) reads with `duo_pinyin_readings_after` and
  `duo_convert_pinyin_after` after the previous word.
- The fields below decide which store entries reach the personal table. They act in the
  simulation's store-to-table step, so the store (`store.py`, `Shared/PersonalWords.swift`) stays
  as it is. The values in the defaults above leave the table as the store gives it.

| Field | Values | Meaning |
| --- | --- | --- |
| `count_first` | true, false | false: a unit whose first candidate was right teaches the store nothing, so only units with a pick count (the effect of `default_increment` 0, which the store refuses). Ticks then rise only on such units, so `half_life` counts learned words, not typed words. |
| `increment_by` | `"unit"`, `"word"` | `"unit"`: every word of a unit with a pick gets `pick_increment`. `"word"`: only the fixed words get it; the other words get `default_increment`. |
| `min_chars` | whole number, 1 or more | A word with fewer characters is a short word. 1: no word is short. |
| `short_scale` | 0 to 1 | The factor on the value of a short word. 0 removes the value. Mode interpolate takes 0 or 1 only. |
| `short_fixed_full` | true, false | true: a short word that was a fixed word at least once gets its full value, whatever `short_scale` says. |
| `min_fixes` | whole number, 0 or more | A word gets a value only after it was a fixed word this many times. The fix counts live beside the store and outlive an entry that the capacity drops. |
| `pairs_across_units` | true, false | Stage A: the last word before a step (the previous unit's last word at step 0, the intended word that ends at the step's start after a pick) forms a pair with each reading's first word, and the pair value enters `p`. The engine scores stay those read with no previous word. Stage B needs this equal to `use_previous`, because the engine forms that pair only when it reads after the word. |

- `"grids"` (read by `sweep.py` only): a list of `{"prefix", "base", "axes"}`. Each grid adds one
  setting per combination of its axes. An axis is a harness field or `"store.<field>"`; the
  setting is `base` with the axis values, named `prefix-field=value-...`.
- `baseline` names the setting that the harm counts compare against.

## Stage A: precompute and replay

The precompute runs once per unit with no personal table. Step 0 stores the deep list: for each
reading its text, `e`, covered letters, lexicon words (`duo_pinyin_segment` of the letters and the
text) and the model number `l`; and the single words of `duo_convert_pinyin`. When the deep list
lacks the intended text, the precompute adds it as one more reading, with its score along its own
lexicon words and no table (the engine reads it with a large value on those words, and the score
less the personal part is that score). While the rest of the intended text is not among the
keyboard's 8 readings, the precompute also stores the step after the longest right start of the
single words, with the keyboard's own list (8 readings, 4 per end).

The replay then emulates the keyboard per setting in pure Python: it adds the personal part of
each reading (word values plus pair values inside the reading), ranks by `e + p`, keeps the top 8
with at most 4 per last word, and applies the model rule. The extra intended reading competes only
when its personal part is above 0.

Limits of stage A, which stage B does not have:

- Only readings in the deep list (and the intended text) can be promoted. A wrong reading that the
  engine with a table would find is missing, so stage A counts too little harm.
- The personal part follows the lexicon cover of each reading's text. The engine takes the best
  path with the values, which can be another cover of the same text.
- Mode interpolate is approximate: the word's own log probability in the lexicon stands in for the
  context log probability that the engine mixes. Use stage B for mode interpolate.
- No readings after a previous word. `use_previous` is refused, because the engine score `e` of
  each reading would change with the previous word, and the precompute holds `e` with no previous
  word. `pairs_across_units` adds only the pair value of the previous word.
- A step that the precompute did not store (the rest of the text was among the 8 readings without
  a table but not with one) counts as one more pick and ends the unit; `missing_steps` counts them.

## Stage B

`stage_b.py` runs the same person loop with the engine's own calls and the personal table set
through `personal_engine.py` before each unit whose table changed. Model numbers come from the
precompute records when the same reading of the same step exists there, otherwise from a live
`zh_predict_cli` call. `--compare` also runs stage A on the same units and reports how often the
first candidates agree.

## Sweep

`sweep.py` runs every setting on every person whose precompute is complete (with `--partial`,
also the complete lines of persons still in progress). Per setting, pooled and per corpus, it
reports the metrics below and a paired comparison with the baseline. The persons are the unit:
for first-candidate accuracy, character accuracy, accuracy at the first occurrence and picks per
unit it gives the pooled difference, a 95% interval from a paired bootstrap that resamples
persons (the pooled difference of each resample), and the count of persons that improve and
that get worse. It writes `results/<NAME>.json` and `results/<NAME>.md`.

## Metrics

Per person and pooled over the units of all persons:

- `first_accuracy`: share of units whose first candidate is the intended text.
- `picks_per_unit`: picks per unit.
- `char_accuracy`: characters of the first candidate equal to the intended character at the same
  place, over the intended characters.
- `failures`: share of units with no right start at some step.
- `repeat_error_rate`: share of wrong first candidates among units whose letters had a wrong first
  candidate at least once before for this person.
- `by_occurrence`: first-candidate accuracy at the Nth unit with the same letters, N = 1, 2, 3, 4+.
- `right_to_wrong`, `wrong_to_right`: share of units whose first candidate changes from right to
  wrong, or wrong to right, against the baseline setting.
