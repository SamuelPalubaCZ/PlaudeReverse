#!/usr/bin/env bash
# Run the pinned Offscribe space policy with synthetic capacities.
set -euo pipefail

checkout=${1:?Usage: offscribe-space-budget.sh OFFSCRIBE_CHECKOUT JAR_DIR}
jars=${2:?A directory with Kotlin compiler/runtime jars is required}
main="$checkout/shared/src/commonMain/kotlin/de/offscribe/core"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

awk '
  NR == 1 || /^import kotlin.random.Random$/ { print }
  /^object RecordingFiles \{/ { extracting = 1 }
  extracting { print }
  extracting && /^}/ { found = 1; exit }
  END { if (!found) exit 1 }
' "$main/recording/Recordings.kt" > "$work/RecordingFiles.kt"

cat > "$work/SpaceBudget.kt" <<'KT'
package de.offscribe.core.errors

fun main() {
    val mib = 1024L * 1024
    val original = 64 * mib
    val reserve = StorageCheck.RESERVE_BYTES
    val firstTransferMin = 2 * original + reserve
    check(reserve == 200 * mib)
    check(StorageCheck.beforeDownload(firstTransferMin - 1, original, original) is StorageVerdict.Blocked)
    check(StorageCheck.beforeDownload(firstTransferMin, original, original) is StorageVerdict.Ok)
    println("PASS A fresh 64 MiB download is approved at 328 MiB free, blocked one byte below")

    val retained = 30 * mib
    val remaining = original - retained
    val resumeMin = remaining + original + reserve
    check(StorageCheck.beforeDownload(resumeMin - 1, remaining, original) is StorageVerdict.Blocked)
    check(StorageCheck.beforeDownload(resumeMin, remaining, original) is StorageVerdict.Ok)
    println("PASS Resuming with 30 MiB already present lowers the required free space to 298 MiB")

    val fiveHourWav = 44 + 5 * 3600 * StorageCheck.RECORDING_BYTES_PER_SECOND
    check(fiveHourWav == 576_000_044L)
    check(firstTransferMin - 2 * original < fiveHourWav)
    println("PASS Download approval does not imply space for a 576000044-byte five-hour playback WAV")

    check(StorageCheck.beforeDownload(reserve - 1, 0, 0) is StorageVerdict.Blocked)
    check(StorageCheck.beforeDownload(reserve, 0, 0) is StorageVerdict.Ok)
    println("PASS The reserve is still applied when the pending download list is empty")
}
KT

java -cp "$jars/*" org.jetbrains.kotlin.cli.jvm.K2JVMCompiler \
  -no-stdlib -no-reflect -classpath "$jars/kotlin-stdlib-1.9.24.jar" -d "$work/check.jar" \
  "$work/RecordingFiles.kt" "$main/errors/StorageCheck.kt" "$work/SpaceBudget.kt"
java -cp "$jars/*:$work/check.jar" de.offscribe.core.errors.SpaceBudgetKt
