#!/bin/bash
# Run only with trusted, reviewed checkouts at the exact revisions in revize.csv.
set -eu
tests="$(cd "$(dirname "$0")" && pwd)"
cd "${1:?Pass directory containing owner/repo trees and jars}"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
K=maxx1337/offscribe/shared/src/commonMain/kotlin/de/offscribe/core
T=maxx1337/offscribe/shared/src/commonTest/kotlin/de/offscribe/core
A=RemiPelloux/OpenPlod/src-tauri/gen/android/app/src/main/java/com/openplod/vault/DirectPlaudProtocol.kt
P=byescaleira/plaud-bridge/Sources/PlaudProtocol
shasum -a 256 -c "$tests/inputs.sha256" >/dev/null
sed -n '13,14p;33,36p' "$A" > "$tmp/Advertisement.kt"
{ head -1 "$K/plaud/PlaudResponses.kt"; sed -n '162,167p' "$K/plaud/PlaudResponses.kt"; } > "$tmp/DeviceRecording.kt"
{ head -1 "$K/asr/LongForm.kt"; sed -n '126,135p' "$K/asr/LongForm.kt"; } > "$tmp/TranscriptSegment.kt"
CP=$(echo jars/*.jar | tr ' ' ':')
java -cp 'jars/*' org.jetbrains.kotlin.cli.jvm.K2JVMCompiler -no-stdlib -no-reflect -cp "$CP" \
 "$K/bytes/Bytes.kt" "$K/plaud/"{PlaudAdvertisement,PlaudModel,PlaudLink,PlaudAutoSync,DeletedPlaudRecordings}.kt \
 "$K/diagnostics/"{Observations,PlaudDiagnostics}.kt "$K/audio/"{OggCrc,OggValidator,PlaudMarks,OggOpusDemuxer,Pcm16Wav,WavReader,Waveform}.kt \
 "$K/recording/RecordingMarks.kt" "$T/testing/OggTestData.kt" "$T/plaud/"{PlaudAutoSync,PlaudAdvertisement,DeletedPlaudRecordings}Test.kt \
 "$T/audio/"{PlaudMarks,OggValidator,OggOpusDemuxer,Pcm16Wav,WavReader,Waveform}Test.kt "$T/diagnostics/PlaudDiagnosticsTest.kt" \
 "$tmp/"*.kt "$tests/"*.kt -d "$tmp/classes"
java -cp "$tmp/classes:jars/*" org.junit.runner.JUnitCore \
 de.offscribe.core.plaud.{PlaudAdvertisement,PlaudAutoSync,DeletedPlaudRecordings}Test \
 de.offscribe.core.diagnostics.PlaudDiagnosticsTest de.offscribe.core.audio.{PlaudMarks,OggValidator,OggOpusDemuxer,Pcm16Wav,WavReader,Waveform}Test
ffmpeg -v error -f lavfi -i "sine=frequency=445:duration=3" -ac 1 -ar 48000 -c:a libopus "$tmp/sample.ogg"
ffmpeg -v error -i "$tmp/sample.ogg" -ar 16000 -ac 1 -c:a pcm_s16le "$tmp/sample.wav"
java -cp "$tmp/classes:jars/*" Playback883Kt "$tmp/sample.ogg" "$tmp/sample.wav"
java -cp "$tmp/classes:jars/*" Profile883Kt
java -cp "$tmp/classes:jars/*" Android883Kt
swiftc "$P/Advertisement.swift" "$P/Data+LittleEndian.swift" "$tests/Bridge883.swift" -o "$tmp/bridge"
"$tmp/bridge"
node "$tests/OpenPlod883.mjs" RemiPelloux/OpenPlod/src/sync/plaud-protocol.ts
python3 "$tests/Parsers883.py" .
. "$tests/compare.sh"
