#!/usr/bin/env bash
# Run upstream waveform and transcript follow tests with pinned Kotlin/JUnit jars.
set -euo pipefail

checkout=${1:?Usage: offscribe-local-playback.sh OFFSCRIBE_CHECKOUT JAR_DIR}
jars=${2:?A directory with Kotlin compiler/runtime and JUnit jars is required}
main="$checkout/shared/src/commonMain/kotlin/de/offscribe/core"
tests="$checkout/shared/src/commonTest/kotlin/de/offscribe/core"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

# Keep the original data model and settings without pulling in the ASR engine.
awk '
  NR == 1 { print }
  /^class TranscriptSegment\(/ || /^object LongFormSettings \{/ { extracting = 1 }
  extracting { print }
  extracting && /^}/ { found++; extracting = 0 }
  END { if (found != 2) exit 1 }
' "$main/asr/LongForm.kt" > "$work/TranscriptSegment.kt"

classpath="$jars/kotlin-stdlib-1.9.24.jar:$jars/kotlin-test-1.9.24.jar:$jars/kotlin-test-junit-1.9.24.jar:$jars/junit-4.13.2.jar"
java -cp "$jars/*" org.jetbrains.kotlin.cli.jvm.K2JVMCompiler \
  -no-stdlib -no-reflect -classpath "$classpath" -d "$work/check.jar" \
  "$work/TranscriptSegment.kt" "$main/audio/Waveform.kt" \
  "$main/asr/TranscriptFollower.kt" "$main/asr/WordTiming.kt" \
  "$tests/audio/WaveformTest.kt" "$tests/asr/TranscriptFollowerTest.kt"
java -cp "$jars/*:$work/check.jar" org.junit.runner.JUnitCore \
  de.offscribe.core.audio.WaveformTest de.offscribe.core.asr.TranscriptFollowerTest
