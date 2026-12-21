#!/usr/bin/env bash
# Run OpenPlod's real Whisper adapter with a synthetic compressed audio file.
set -euo pipefail

checkout=${1:?Usage: openplod-czech-asr.sh OPENPLOD_CHECKOUT SMALL_MODEL}
small_model=${2:?Path to a small multilingual Whisper model}
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
mkdir "$work/models"
ln -s "$(cd "$(dirname "$small_model")" && pwd)/$(basename "$small_model")" "$work/models/ggml-small.bin"
say -v Iveta -r 155 -o "$work/reference.aiff" \
  'Tento krátký záznam ověřuje přepis češtiny. Zítra dopoledne zavoláme technikovi. Magnetický kabel dorazí ve čtvrtek.'
ffmpeg -v error -i "$work/reference.aiff" -ar 16000 -ac 1 -c:a libopus "$work/reference.ogg"

cat > "$work/adapter.mts" <<'TS'
import assert from "node:assert/strict";
import { resolve } from "node:path";
import { pathToFileURL } from "node:url";

const [checkout, input] = process.argv.slice(2);
const { WhisperEngine } = await import(pathToFileURL(resolve(checkout, "src/transcription/whisper.ts")).href);
const engine = new WhisperEngine();
const phases: string[] = [];
const output = await engine.transcribeFile(input, {
  model: "small",
  language: "cs",
  onCheckpoint: ({ phase }: { phase: string }) => phases.push(phase),
});
assert.equal(output.success, true, output.error);
assert.deepEqual(phases, ["converting", "transcribing"]);
assert.match(output.fullText.toLocaleLowerCase("cs"), /magnetický kabel/);
assert.ok(output.segments.every(({ start, end }: { start: number, end: number }) => start >= 0 && end > start));
console.log("PASS OpenPlod converted a local Ogg file and returned Czech transcript segments");
console.log(JSON.stringify({ phases, model: output.metadata.model, duration: output.duration, text: output.fullText }));
TS

sandbox-exec -p '(version 1) (allow default) (deny network*)' \
  env -i PATH="$PATH" HOME="$work" WHISPER_BIN="$(command -v whisper-cli)" WHISPER_MODELS_DIR="$work/models" \
  "$(command -v bun)" "$work/adapter.mts" "$checkout" "$work/reference.ogg"
