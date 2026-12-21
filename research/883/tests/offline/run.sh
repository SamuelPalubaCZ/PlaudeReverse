#!/bin/bash
set -eu
t=$(cd "$(dirname "$0")" && pwd)
cd "${1:?directory with pinned repositories and jars}"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
K=maxx1337/offscribe/shared/src/commonMain/kotlin/de/offscribe/core
T=maxx1337/offscribe/shared/src/commonTest/kotlin/de/offscribe/core
shasum -a 256 -c "$t/inputs.sha256" >/dev/null
# Parse only the container header, no payload, account or crypto.
sed -n '1,4p;16,30p;42,73p' "$K/audio/PlaudAudioFile.kt" > "$tmp/Header.kt"
{ head -1 "$K/audio/OggValidator.kt"; grep '^open class InvalidAudioException' "$K/audio/OggValidator.kt"; } > "$tmp/Exception.kt"
{ head -33 "$T/plaud/AssemblersTest.kt"; echo '}'; } | sed 's/AssemblersTest/List22Test/g;s/Assembler(5, 20)/Assembler(5, 22)/g' > "$tmp/List22Test.kt"
sed '/fun olderProtocols/,$d' "$T/plaud/DownloadTrackerTest.kt" | sed '$d;s/DownloadTrackerTest/Download22Test/g;s/, 300, 20)/, 300, 22)/g' > "$tmp/Download22Test.kt"
echo '}' >> "$tmp/Download22Test.kt"
CP=$(echo jars/*.jar | tr ' ' ':')
java -cp 'jars/*' org.jetbrains.kotlin.cli.jvm.K2JVMCompiler -no-stdlib -no-reflect -cp "$CP" \
 "$K/bytes/Bytes.kt" "$K/plaud/"{PlaudPackets,PlaudResponses,PlaudStatus,DownloadTracker,RecordingClock,TransferFollower}.kt \
 "$T/plaud/"{PlaudStatus,RecordingClock,TransferFollower,DownloadTracker}Test.kt \
 "$tmp/"*.kt "$t/HeaderTest.kt" -d "$tmp/classes"
for group in HeaderTest de.offscribe.core.plaud.{List22Test,Download22Test,PlaudStatusTest,RecordingClockTest,TransferFollowerTest,DownloadTrackerTest}; do
  echo "$group"
  java -cp "$tmp/classes:jars/*" org.junit.runner.JUnitCore "$group"
done
