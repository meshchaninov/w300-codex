#!/bin/sh
set -eu
project=$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)
python="$project/build/voice/venv/bin/python"
if [ ! -x "$python" ]; then
  echo 'Missing project voice environment: build/voice/venv' >&2
  exit 1
fi
exec env -u VIRTUAL_ENV HF_HOME="$project/build/voice/hf-cache" \
 "$python" "$project/scripts/ram_voice_host.py" "$@"
