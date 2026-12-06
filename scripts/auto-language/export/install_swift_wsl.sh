#!/usr/bin/env bash
# Installs a Swift toolchain in WSL Ubuntu with swiftly, for local checks of Shared/AutoLanguage.swift.
set -euo pipefail
cd ~
if [ ! -x ~/.local/share/swiftly/bin/swiftly ]; then
  curl -sSfLO "https://download.swift.org/swiftly/linux/swiftly-$(uname -m).tar.gz"
  tar zxf "swiftly-$(uname -m).tar.gz"
  ./swiftly init --quiet-shell-followup --assume-yes --skip-install
fi
. "${SWIFTLY_HOME_DIR:-$HOME/.local/share/swiftly}/env.sh"
swiftly install --use --assume-yes latest
swift --version
