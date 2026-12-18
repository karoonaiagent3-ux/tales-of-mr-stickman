#!/usr/bin/env bash
# Kokoro-82M (Apache-2.0) ONNX weights + voices from the kokoro-onnx GitHub release. Cached by actions/cache.
set -euo pipefail
dir="${1:-/opt/kokoro}"; mkdir -p "$dir"
base=https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0
for f in kokoro-v1.0.int8.onnx voices-v1.0.bin; do
  [ -s "$dir/$f" ] || curl -fsSL -o "$dir/$f" "$base/$f"
done
ls -la "$dir"
