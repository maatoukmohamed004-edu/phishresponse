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
# v2: Kokoro-82M (ONNX) voice + a speech recogniser to check intelligibility / pronunciation offline
uv pip install --python .venv -q kokoro-onnx==0.4.9 soundfile faster-whisper==1.1.1 requests
K=https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0
[ -f voices/kokoro-v1.0.onnx ] || curl -sSL -o voices/kokoro-v1.0.onnx "$K/kokoro-v1.0.onnx"
[ -f voices/voices-v1.0.bin ] || curl -sSL -o voices/voices-v1.0.bin "$K/voices-v1.0.bin"
echo "KOKORO READY"
