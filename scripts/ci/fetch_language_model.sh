#!/usr/bin/env bash
# Downloads the three files of the language models that are too large for the repository: the
# llama.cpp framework, the English model file and the Chinese model file. Each file has a fixed
# address and must match a fixed SHA-256 value. A file that is already in place and matches is kept.
#
# Usage: fetch_language_model.sh [framework] [model] [chinese]
# Without an argument the script fetches all three. Run it before "xcodegen generate", because
# XcodeGen adds a model to both targets only when the file is in Shared/.
set -euo pipefail
cd "$(dirname "$0")/../.."

# llama.cpp at release b4846, built and signed by the azooKey project for its own keyboard
# extension. The same file and SHA-256 value are in the Package.swift of
# https://github.com/azooKey/AzooKeyKanaKanjiConverter.
framework_url="https://github.com/azooKey/llama.cpp/releases/download/b4846/signed-llama.xcframework.zip"
framework_sha256="db3b13169df8870375f212e6ac21194225f1c85f7911d595ab64c8c790068e0a"
framework_dir="Vendor"

# SmolLM2-135M with a LoRA fine-tune for the re-ranker in the typed format, merged and stored with
# weights of about 4 bits (Q4_K_M). scripts/lm-domain trained it on everyday text and on text of
# the work area "AI and software" (the arm dom-s100-seed1 of docs/lm-domain-design.md), and the
# release lm-domain-candidate-1 of this repository holds the file. scripts/lm-domain/candidate.json
# names the same address and SHA-256 value.
model_url="https://github.com/YilongJu/iphone-duo-keyboard/releases/download/lm-domain-candidate-1/smollm2-lora-domain-s100-seed1.Q4_K_M.gguf"
model_sha256="8c0835e0eeb4787b853b4223facc14612d4d1b6c4bd7e33f7ad1ff9fc167dec8"
model_path="Shared/smollm2-lora-domain-s100-seed1.Q4_K_M.gguf"

# Wenzhong2.0-GPT2-110M with a full fine-tune for the re-ranking of the Pinyin readings, stored
# with weights of about 4 bits (Q4_K_M). scripts/zh-lm/finetune trained it (the model of step 5000
# of the run wenzhong2-gpt2-110m-full-8k), and docs/zh-lm-benchmark.md gives its results as option
# B. The release zh-lm-candidate-1 of this repository holds the file.
chinese_url="https://github.com/YilongJu/iphone-duo-keyboard/releases/download/zh-lm-candidate-1/wenzhong2-gpt2-110m-ft.Q4_K_M.gguf"
chinese_sha256="a534daab1bb85f74e1ed83def25d67ab1a7587cda0b4931f40ca56f87a4d3d8e"
chinese_path="Shared/wenzhong2-gpt2-110m-ft.Q4_K_M.gguf"

sha256_of() {
  shasum -a 256 "$1" | cut -d ' ' -f 1
}

# Downloads <address> to <path> and stops when the file does not match <SHA-256 value>.
download() {
  local url="$1" path="$2" expected="$3" part actual
  if [ -f "$path" ] && [ "$(sha256_of "$path")" = "$expected" ]; then
    echo "kept $path"
    return 0
  fi
  mkdir -p "$(dirname "$path")"
  part=$(mktemp)
  curl --fail --location --silent --show-error --retry 3 --output "$part" "$url"
  actual=$(sha256_of "$part")
  if [ "$actual" != "$expected" ]; then
    rm -f "$part"
    echo "error: $url has the SHA-256 value $actual, expected $expected" >&2
    exit 1
  fi
  mv "$part" "$path"
  echo "fetched $path ($(wc -c < "$path" | tr -d ' ') bytes)"
}

fetch_framework() {
  download "$framework_url" "$framework_dir/signed-llama.xcframework.zip" "$framework_sha256"
  rm -rf "$framework_dir/llama.xcframework"
  unzip -q "$framework_dir/signed-llama.xcframework.zip" -d "$framework_dir"
  test -f "$framework_dir/llama.xcframework/ios-arm64/llama.framework/llama"
  echo "unpacked $framework_dir/llama.xcframework"
}

fetch_model() {
  download "$model_url" "$model_path" "$model_sha256"
}

fetch_chinese() {
  download "$chinese_url" "$chinese_path" "$chinese_sha256"
}

if [ "$#" -eq 0 ]; then
  set -- framework model chinese
fi
for part in "$@"; do
  case "$part" in
    framework) fetch_framework ;;
    model) fetch_model ;;
    chinese) fetch_chinese ;;
    *)
      echo "usage: fetch_language_model.sh [framework] [model] [chinese]" >&2
      exit 2
      ;;
  esac
done
