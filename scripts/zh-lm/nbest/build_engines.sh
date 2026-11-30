#!/usr/bin/env bash
# Builds the typing engine twice in WSL, for the checks of the n-best readings:
#   build/zh-lm/engine/duo_cli          the engine of this worktree (Engine/)
#   build/zh-lm/engine/duo_cli_strict   the same, with all warnings as errors
#   build/zh-lm/engine/duo_cli_checked  the same, with the address and undefined-behavior checks
#   build/zh-lm/engine-before/duo_cli   the engine of the last commit, which the caller copies
#                                       into build/zh-lm/engine-before/ with "git show HEAD:..."
#
# Usage, from the worktree root in WSL: bash scripts/zh-lm/nbest/build_engines.sh
# Every compile runs on cores 0-23 at nice 10, so the machine keeps free processor time.
set -euo pipefail
cd "$(dirname "$0")/../../.."
run="taskset -c 0-23 nice -n 10"

$run gcc -std=c11 -O2 Engine/duo_engine.c Engine/duo_cli.c -lm -o build/zh-lm/engine/duo_cli
$run gcc -std=c11 -O2 -Wall -Wextra -Wpedantic -Werror Engine/duo_engine.c Engine/duo_cli.c -lm \
  -o build/zh-lm/engine/duo_cli_strict
$run gcc -std=c11 -O1 -g -Wall -Wextra -Wpedantic -Werror -fsanitize=address,undefined -fno-sanitize-recover=all \
  Engine/duo_engine.c Engine/duo_cli.c -lm -o build/zh-lm/engine/duo_cli_checked
$run gcc -std=c11 -O2 build/zh-lm/engine-before/duo_engine.c build/zh-lm/engine-before/duo_cli.c -lm \
  -o build/zh-lm/engine-before/duo_cli
echo "built build/zh-lm/engine/duo_cli, duo_cli_strict, duo_cli_checked and build/zh-lm/engine-before/duo_cli"
