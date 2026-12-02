#!/bin/bash
# Встановлення на macOS (потрібен Homebrew: https://brew.sh). Запуск із теки набору: bash install/mac.sh
set -e
ROOT="$(cd "$(dirname "$0")/.." && pwd)"

echo "1/4 ffmpeg, whisper.cpp, node"
for p in ffmpeg whisper-cpp node; do brew list "$p" >/dev/null 2>&1 || brew install "$p"; done

echo "2/4 numpy"
python3 -c "import numpy" 2>/dev/null || python3 -m pip install --user numpy || python3 -m pip install --user --break-system-packages numpy

echo "3/4 модель large-v3-turbo (1,6 ГБ)"
mkdir -p "$ROOT/models"
M="$ROOT/models/ggml-large-v3-turbo.bin"
[ -f "$M" ] || { curl -L --fail -o "$M.part" "https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-large-v3-turbo.bin" && mv "$M.part" "$M"; }

echo "4/4 перевірка"
cd "$ROOT" && python3 -m montage doctor
