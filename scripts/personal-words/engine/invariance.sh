#!/usr/bin/env bash
# Proves that the engine with the personal table gives bit for bit the outputs of the engine at
# git HEAD when duo_params.personal is NULL, and measures the time per case before and after,
# also with a random personal table. Runs in WSL:
#     bash /mnt/d/Github/iphone-duo-keyboard/scripts/personal-words/engine/invariance.sh
# Work files go to $HOME/personal-words-invariance; the summary goes to out/invariance.txt.
set -euo pipefail
ROOT=/mnt/d/Github/iphone-duo-keyboard
HERE="$ROOT/scripts/personal-words/engine"
WORK="$HOME/personal-words-invariance"
JOBS=8
mkdir -p "$WORK/base" "$WORK/new" "$WORK/in" "$WORK/out" "$HERE/out"

# The engine at git HEAD, and the engine of the working tree.
for file in duo_engine.c duo_engine.h duo_cli.c; do
    git -c safe.directory='*' -C "$ROOT" show "HEAD:Engine/$file" | tr -d '\r' > "$WORK/base/$file"
    tr -d '\r' < "$ROOT/Engine/$file" > "$WORK/new/$file"
done
tr -d '\r' < "$HERE/invariance_dump.c" > "$WORK/invariance_dump.c"
for build in base new; do
    gcc -std=c11 -O2 -I "$WORK/$build" "$WORK/$build/duo_cli.c" "$WORK/$build/duo_engine.c" -lm -o "$WORK/$build/duo_cli"
    gcc -std=c11 -O2 -I "$WORK/$build" "$WORK/invariance_dump.c" "$WORK/$build/duo_engine.c" -lm -o "$WORK/$build/dump"
done
gcc -std=c11 -O2 -DPERSONAL_API -I "$WORK/new" "$WORK/invariance_dump.c" "$WORK/new/duo_engine.c" -lm -o "$WORK/new/dump_table"
# The same engine with a plain binary search in place of the place per depth of the predicted
# words, to show that the faster search gives the same predictions with a table.
mkdir -p "$WORK/plain"
cp "$WORK/new/duo_engine.h" "$WORK/plain/"
sed -e 's/prediction_place_at_depth(context, depth, /prediction_place(context, /' \
    -e 's/prediction_place_at_depth(walk->personal, depth, /prediction_place(walk->personal, /' \
    "$WORK/new/duo_engine.c" > "$WORK/plain/duo_engine.c"
if [ "$(grep -c 'prediction_place_at_depth(' "$WORK/plain/duo_engine.c")" != "1" ]; then
    echo "the plain-search copy still calls prediction_place_at_depth" >&2
    exit 1
fi
gcc -std=c11 -O2 -DPERSONAL_API -I "$WORK/plain" "$WORK/invariance_dump.c" "$WORK/plain/duo_engine.c" -lm -o "$WORK/plain/dump_table"

python3 "$HERE/make_inputs.py" "$ROOT/scripts/typing-evaluation/cases" "$WORK/in"

PINYIN="$ROOT/Shared/lexicon-pinyin.bin"
ENGLISH="$ROOT/Shared/lexicon-english.bin"
SUPPLEMENT="$ROOT/Shared/supplement-ai-software.bin"
TABLE="$ROOT/Shared/word-table-smollm2.bin"

# One job per line: name, then the command, run at low priority with at most $JOBS at once.
jobs_file="$WORK/jobs.txt"
: > "$jobs_file"
for build in base new; do
    B="$WORK/$build"
    cat >> "$jobs_file" <<EOF
$build.cli_pinyin	$B/duo_cli pinyin $PINYIN score=1 < $WORK/in/pinyin.tsv
$build.cli_candidates	$B/duo_cli pinyin $PINYIN candidates=20 < $WORK/in/pinyin.tsv
$build.cli_nbest	$B/duo_cli pinyin-nbest $PINYIN nbest=8 keep=4 < $WORK/in/pinyin.tsv
$build.cli_english	$B/duo_cli english $ENGLISH supplement=$SUPPLEMENT < $WORK/in/english.tsv
$build.cli_predict	$B/duo_cli predict $ENGLISH supplement=$SUPPLEMENT < $WORK/in/predict.tsv
$build.dump_pinyin	$B/dump pinyin $PINYIN < $WORK/in/pinyin.tsv
$build.dump_english	$B/dump english $ENGLISH $SUPPLEMENT < $WORK/in/english.tsv
$build.dump_predict	$B/dump predict $ENGLISH $SUPPLEMENT $TABLE < $WORK/in/predict.tsv
EOF
done
for mode in 1 2; do
    cat >> "$jobs_file" <<EOF
table$mode.dump_pinyin	PERSONAL_TABLE=20000,50000,7,$mode $WORK/new/dump_table pinyin $PINYIN < $WORK/in/pinyin.tsv
table$mode.dump_english	PERSONAL_TABLE=20000,50000,7,$mode $WORK/new/dump_table english $ENGLISH $SUPPLEMENT < $WORK/in/english.tsv
table$mode.dump_predict	PERSONAL_TABLE=20000,50000,7,$mode $WORK/new/dump_table predict $ENGLISH $SUPPLEMENT $TABLE < $WORK/in/predict.tsv
plain$mode.dump_predict	PERSONAL_TABLE=20000,50000,7,$mode $WORK/plain/dump_table predict $ENGLISH $SUPPLEMENT $TABLE < $WORK/in/predict.tsv
EOF
done

run_job() {
    local name="$1" command="$2"
    nice -n 15 bash -c "$command" > "$WORK/out/$name.txt" 2> "$WORK/out/$name.err"
    echo "done $name"
}
export -f run_job
export WORK
while IFS=$'\t' read -r name command; do
    while [ "$(jobs -rp | wc -l)" -ge "$JOBS" ]; do wait -n; done
    run_job "$name" "$command" &
done < "$jobs_file"
wait

summary="$HERE/out/invariance.txt"
{
    echo "Invariance of the engine with duo_params.personal == NULL against git HEAD $(git -c safe.directory='*' -C "$ROOT" rev-parse --short HEAD)"
    echo "Inputs: $(wc -l < "$WORK/in/pinyin.tsv") Pinyin cases, $(wc -l < "$WORK/in/english.tsv") English cases, $(wc -l < "$WORK/in/predict.tsv") prediction inputs"
    echo
    for name in cli_pinyin cli_candidates cli_nbest cli_english cli_predict dump_pinyin dump_english dump_predict; do
        if cmp -s "$WORK/out/base.$name.txt" "$WORK/out/new.$name.txt"; then verdict="identical"; else verdict="DIFFERENT"; fi
        lines=$(wc -l < "$WORK/out/new.$name.txt")
        echo "$name: $verdict ($lines lines)"
        echo "    HEAD:  $(tail -n 1 "$WORK/out/base.$name.err")"
        echo "    new:   $(tail -n 1 "$WORK/out/new.$name.err")"
    done
    echo
    echo "With a random personal table of 20000 words and 50000 pairs (new engine):"
    for mode in 1 2; do
        for name in dump_pinyin dump_english dump_predict; do
            echo "mode $mode $name: $(tail -n 1 "$WORK/out/table$mode.$name.err")"
        done
        if cmp -s "$WORK/out/table$mode.dump_predict.txt" "$WORK/out/plain$mode.dump_predict.txt"; then verdict="identical"; else verdict="DIFFERENT"; fi
        echo "mode $mode predictions with the place per depth against a plain binary search: $verdict"
        echo "    plain search: $(tail -n 1 "$WORK/out/plain$mode.dump_predict.err")"
    done
} > "$summary"
cat "$summary"
