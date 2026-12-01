#!/bin/sh
# Dependencies/model are prepared once; subsequent recognition stays local.
set -eu
umask 077
project_dir=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
cd "$project_dir"
exec env -u VIRTUAL_ENV UV_CACHE_DIR=/private/tmp/w300-uv-cache \
  HF_HOME="$project_dir/build/voice/hf-cache" \
  uv run --offline --no-project \
  --python python3.11 \
  --with faster-whisper==1.2.1 python scripts/voice_bridge.py "$@"
