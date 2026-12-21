#!/usr/bin/env bash
# Run Whisper against synthetic Czech speech with process networking disabled.
set -euo pipefail

if [[ $# -lt 1 ]]; then
  printf '%s\n' 'Usage: local-czech-asr.sh WHISPER_MODEL [WHISPER_MODEL ...]' >&2
  exit 2
fi
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
reference='Tento krátký záznam ověřuje přepis češtiny. Zítra dopoledne zavoláme technikovi. Magnetický kabel dorazí ve čtvrtek.'
printf '%s\n' "$reference" > "$work/reference.txt"

say -v Iveta -r 155 -o "$work/reference.aiff" "$reference"
ffmpeg -v error -i "$work/reference.aiff" -ar 16000 -ac 1 -c:a pcm_s16le "$work/reference.wav"
printf 'Reference: %s\n' "$reference"
ffprobe -v error -show_entries format=duration -of default=noprint_wrappers=1 "$work/reference.wav"
printf '%s\n' 'Whisper process profile: (version 1) (allow default) (deny network*)'

for model in "$@"; do
  shasum -a 256 "$model" | awk -v model="$(basename "$model")" '{print "Model: " model " sha256=" $1}'
  if ! sandbox-exec -p '(version 1) (allow default) (deny network*)' \
    whisper-cli -m "$model" -f "$work/reference.wav" -l cs -t 4 --no-gpu --no-fallback \
    --output-json --output-file "$work/result" > "$work/engine.log" 2>&1; then
    tail -25 "$work/engine.log" >&2
    exit 1
  fi
  python3 - "$work/reference.txt" "$work/result.json" <<'PY'
import json
from pathlib import Path
import re
import sys
import unicodedata


def words(text):
    return re.findall(r"[^\W_]+", unicodedata.normalize("NFC", text).casefold())


def edit_distance(expected, recognized):
    previous = list(range(len(recognized) + 1))
    for row, left in enumerate(expected, 1):
        current = [row]
        for col, right in enumerate(recognized, 1):
            current.append(min(previous[col] + 1, current[col - 1] + 1,
                               previous[col - 1] + (left != right)))
        previous = current
    return previous[-1]


expected = words(Path(sys.argv[1]).read_text())
result = json.loads(Path(sys.argv[2]).read_text())
segments = result["transcription"]
assert segments
recognized = " ".join(segment["text"].strip() for segment in segments)
assert recognized
for segment in segments:
    timestamps = segment["timestamps"]
    print(f'{timestamps["from"]}–{timestamps["to"]} {segment["text"].strip()}')
errors = edit_distance(expected, words(recognized))
print(f"Word errors (ignoring case and punctuation): {errors}/{len(expected)}")
PY
done
