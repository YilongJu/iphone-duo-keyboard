#!/usr/bin/env bash
# Compiles Shared/AutoLanguage.swift with swift_check/main.swift in WSL and runs the check.
set -euo pipefail
. "${SWIFTLY_HOME_DIR:-$HOME/.local/share/swiftly}/env.sh"
ROOT=/mnt/d/Github/iphone-duo-keyboard/build/worktrees/auto-lang
OUT=/tmp/auto-language-swift-check
mkdir -p "$OUT"
swiftc -swift-version 5 -O "$ROOT/Shared/AutoLanguage.swift" "$ROOT/scripts/auto-language/export/swift_check/main.swift" -o "$OUT/check"
"$OUT/check" "$ROOT"
