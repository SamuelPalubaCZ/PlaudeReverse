#!/usr/bin/env bash
# Exercise a real two-piece local transcription and restart OpenPlod's worker.
set -euo pipefail

checkout=${1:?Usage: openplod-long-offline.sh OPENPLOD_CHECKOUT SMALL_MODEL}
small_model=${2:?Path to a small multilingual Whisper model}
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
mkdir "$work/models"
ln -s "$(cd "$(dirname "$small_model")" && pwd)/$(basename "$small_model")" "$work/models/ggml-small.bin"
say -v Iveta -r 155 -o "$work/first.aiff" 'První část uzavírá zkoušku přepisu.'
say -v Iveta -r 155 -o "$work/second.aiff" 'Magnetický kabel dorazí ve čtvrtek.'
ffmpeg -v error -i "$work/first.aiff" -i "$work/second.aiff" \
  -filter_complex '[0:a]apad=whole_dur=11[first];[first][1:a]concat=n=2:v=0:a=1' \
  -ar 16000 -ac 1 -c:a libopus "$work/recording.ogg"

cat > "$work/adapter.mts" <<'TS'
import assert from "node:assert/strict";
import { basename, resolve } from "node:path";
import { pathToFileURL } from "node:url";
import { readFileSync, writeFileSync } from "node:fs";

const [checkout, input, checkpointFile, mode] = process.argv.slice(2);
const source = (name: string) => pathToFileURL(resolve(checkout, "src/transcription", name)).href;
const { WhisperEngine } = await import(source("whisper.ts"));
const { chunkPlan, ffmpegSplitter, mergeChunks, transcribeChunks } = await import(source("long-audio.ts"));

const duration = await ffmpegSplitter.probe(input);
const plan = chunkPlan("whisper", { durationSeconds: duration, fileBytes: 1, chunkAboveMinutes: 0.1 }, 8, 2);
assert.equal(plan?.length, 2);
const controller = new AbortController();
const calls: string[] = [];
const engine = new WhisperEngine();
const checkpoint = mode === "resume" ? JSON.parse(readFileSync(checkpointFile, "utf8")) : undefined;
const options = {
  local: true, model: "small", language: "cs", provider: "whisper", checkpoint,
  signal: controller.signal,
  save: (state: { phase: string }) => {
    writeFileSync(checkpointFile, JSON.stringify(state));
    if (mode === "interrupt" && state.phase === "chunk-done") controller.abort(new Error("Fixture stop after first chunk"));
  },
};
const run = () => transcribeChunks((path: string, opts: unknown) => {
  calls.push(basename(path));
  return engine.transcribeFile(path, opts);
}, input, plan, duration, options);

if (mode === "interrupt") {
  await assert.rejects(run, /Fixture stop after first chunk/);
  assert.deepEqual(calls, ["chunk-0.mp3"]);
  const saved = JSON.parse(readFileSync(checkpointFile, "utf8"));
  assert.equal(saved.progress.done, 1);
  assert.equal(saved.inFlight, false);
  console.log("PASS Local process stopped after saving its first completed chunk");
} else {
  assert.equal(checkpoint.progress.done, 1);
  const resumed = await run();
  assert.equal(resumed.success, true, resumed.error);
  assert.deepEqual(calls, ["chunk-1.mp3"]);
  assert.match(resumed.fullText.toLocaleLowerCase("cs"), /magnetický kabel/);
  assert.deepEqual(resumed.segments.slice(0, checkpoint.chunks.results[0].segments.length),
    checkpoint.chunks.results[0].segments);
  assert.ok(resumed.segments.at(-1).start >= 8);
  console.log("PASS Fresh process transcribed only the second chunk and restored its absolute times");
  console.log(resumed.segments.map(({ start, end, text }) => `${start}–${end} ${text}`).join("\n"));

  const fakeChunk = (index: number, segments: unknown[]) => ({ index, engine: "whisper.cpp",
    fullText: "", segments, duration: 10, confidence: null, metadata: {} });
  const result = mergeChunks(plan, [
    fakeChunk(0, [{ start: 5, end: 9, text: "Překryv", confidence: null }]),
    fakeChunk(1, [{ start: 0, end: 3, text: "Překryv a nová slova", confidence: null }]),
  ], duration);
  assert.equal(result.fullText, "Překryv");
  console.log("PASS A segment crossing the join without word times loses its unique trailing words");
}
TS

for mode in interrupt resume; do
  sandbox-exec -p '(version 1) (allow default) (deny network*)' \
    env -i PATH="$PATH" HOME="$work" WHISPER_BIN="$(command -v whisper-cli)" WHISPER_MODELS_DIR="$work/models" \
    "$(command -v bun)" "$work/adapter.mts" "$checkout" "$work/recording.ogg" "$work/checkpoint.json" "$mode"
done
