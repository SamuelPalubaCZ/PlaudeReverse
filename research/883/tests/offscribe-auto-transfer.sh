#!/usr/bin/env bash
# Run upstream auto-transfer policies plus checks for timestamps going backward.
set -euo pipefail

checkout=${1:?Usage: offscribe-auto-transfer.sh OFFSCRIBE_CHECKOUT JAR_DIR}
jars=${2:?A directory with Kotlin compiler/runtime and JUnit jars is required}
main="$checkout/shared/src/commonMain/kotlin/de/offscribe/core/plaud"
tests="$checkout/shared/src/commonTest/kotlin/de/offscribe/core/plaud"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

awk '
  NR == 1 { print }
  /^data class DeviceRecording\(/ { extracting = 1 }
  extracting { print }
  extracting && /^\)/ { found = 1; exit }
  END { if (!found) exit 1 }
' "$main/PlaudResponses.kt" > "$work/DeviceRecording.kt"

cat > "$work/ClockChecks.kt" <<'KT'
package de.offscribe.core.plaud

fun main() {
    val policy = AutoSyncPolicy()
    check(policy.failed(nowMillis = 100_000, recorderRecording = true) ==
        AutoSyncPolicy.Decision.Later(160_000))
    check(policy.decide(nowMillis = 40_000) == AutoSyncPolicy.Decision.Later(160_000))
    check(policy.decide(nowMillis = 160_000) == AutoSyncPolicy.Decision.Connect)
    println("PASS A backward wall-clock jump can extend the observed wait until the stored deadline")

    val profile = AutoSyncRecorder("8830000000000001", "fixture", "Synthetic", 22, 300)
    val recordingAfterClockChange = DeviceRecording(250, 10, 0, 0)
    val newerRecording = DeviceRecording(301, 10, 0, 0)
    val chosen = AutoSyncPolicy.toLoad(listOf(recordingAfterClockChange, newerRecording), profile.newerThan) { false }
    check(chosen == listOf(301L))
    println("PASS A fresh recording with a session ID below the saved cutoff is omitted from automatic selection")
}
KT

classpath="$jars/kotlin-stdlib-1.9.24.jar:$jars/kotlin-test-1.9.24.jar:$jars/kotlin-test-junit-1.9.24.jar:$jars/junit-4.13.2.jar"
java -cp "$jars/*" org.jetbrains.kotlin.cli.jvm.K2JVMCompiler \
  -no-stdlib -no-reflect -classpath "$classpath" -d "$work/check.jar" \
  "$work/DeviceRecording.kt" "$main/PlaudAutoSync.kt" "$main/DeletedPlaudRecordings.kt" \
  "$tests/PlaudAutoSyncTest.kt" "$work/ClockChecks.kt"
java -cp "$jars/*:$work/check.jar" org.junit.runner.JUnitCore de.offscribe.core.plaud.PlaudAutoSyncTest
java -cp "$jars/*:$work/check.jar" de.offscribe.core.plaud.ClockChecksKt
