#!/bin/sh
set -eu
project=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
exec env -u VIRTUAL_ENV UV_CACHE_DIR=/private/tmp/w300-uv-cache HF_HOME="$project/build/voice/hf-cache" \
 uv run --offline --no-project --python python3.11 \
 --with faster-whisper==1.2.1 python "$project/scripts/usb_voice_host.py" "$@"
