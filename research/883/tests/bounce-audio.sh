#!/bin/bash
set -euo pipefail

test_dir="$(cd "$(dirname "$0")" && pwd)"
scratch="$(mktemp -d)"
trap 'rm -rf "$scratch"' EXIT
version=2412335dfa0a8eae618d5d536e0f78621cdf6976

mode=short
if [[ "${1:-}" == "--long" ]]; then
    mode=long
    shift
fi

if [[ $# -eq 1 ]]; then
    source_path="$1"
else
    source_path="$scratch/MP3Frames.swift"
    curl -fsSL "https://raw.githubusercontent.com/leo-6C656F/Bounce-App/$version/app/Bounce/Audio/MP3Frames.swift"         -o "$source_path"
fi

make_clip() {
    ffmpeg -hide_banner -loglevel error -f lavfi -i "sine=frequency=$1:sample_rate=$2:duration=$3"         -ac 1 -c:a libmp3lame -b:a 48k "$scratch/$4.mp3"
}

if [[ "$mode" == long ]]; then
    make_clip 440 16000 18000 first
    make_clip 660 16000 2 second
    swiftc -O "$source_path" "$test_dir/BounceAudio.swift" -o "$scratch/audit"
    "$scratch/audit" "$scratch" --long
    ffmpeg -hide_banner -loglevel error -xerror -i "$scratch/merge.mp3" -f null -
    printf 'OK: FFmpeg dekódoval celý spojený výstup\n'
    exit 0
fi

make_clip 440 16000 2 first
make_clip 660 16000 1.2 second
make_clip 660 24000 1 incompatible

swiftc "$source_path" "$test_dir/BounceAudio.swift" -o "$scratch/audit"
"$scratch/audit" "$scratch"
for kind in trim merge; do
    ffmpeg -hide_banner -loglevel error -xerror -i "$scratch/$kind.mp3" -f null -
    printf 'OK: FFmpeg dekódoval výstup %s\n' "$kind"
done
