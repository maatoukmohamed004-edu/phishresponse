#!/usr/bin/env bash
# Installs the video tools OUTSIDE the project environment (video/.venv, video/bin, video/voices).
set -euo pipefail
cd "$(dirname "$0")"
[ -d .venv ] || uv venv --python 3.12 .venv -q
uv pip install --python .venv -q playwright==1.49.1 piper-tts==1.3.0
.venv/bin/python -m playwright install chromium
mkdir -p voices bin
V=https://huggingface.co/rhasspy/piper-voices/resolve/main/en/en_US/lessac/medium
[ -f voices/en_US-lessac-medium.onnx ] || curl -sSL -o voices/en_US-lessac-medium.onnx "$V/en_US-lessac-medium.onnx"
[ -f voices/en_US-lessac-medium.onnx.json ] || curl -sSL -o voices/en_US-lessac-medium.onnx.json "$V/en_US-lessac-medium.onnx.json"
[ -x bin/agg ] || { curl -sSL -o bin/agg https://github.com/asciinema/agg/releases/download/v1.5.0/agg-x86_64-unknown-linux-gnu && chmod +x bin/agg; }
echo "TOOLS READY"
