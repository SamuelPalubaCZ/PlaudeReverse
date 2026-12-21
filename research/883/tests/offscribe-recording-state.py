#!/usr/bin/env python3
"""Check Offscribe's shared clock with synthetic, already interpreted recording events."""
import argparse
from pathlib import Path
import subprocess
import tempfile

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("sources", type=Path, help="directory with the pinned Offscribe tree and jars/")
root = parser.parse_args().sources.resolve()
core = root / "maxx1337/offscribe/shared/src/commonMain/kotlin/de/offscribe/core/plaud"
jars = ":".join(str(path) for path in sorted((root / "jars").glob("*.jar")))

# Only the shape of the surrounding report is needed. The clock under test is unmodified.
report = """
package de.offscribe.core.plaud

data class DeviceReport(
    val recordingSessionId: Long? = null,
    val recordingStarted: Boolean = false,
    val recordingPaused: Boolean = false,
    val recordingResumed: Boolean = false,
    val recordingStopped: Boolean = false,
)
"""

cases = """
import de.offscribe.core.plaud.DeviceReport
import de.offscribe.core.plaud.RecordingClock

fun main() {
    val old = 1_800_000_000L
    val current = old + 90
    val now = current * 1000 + 1_000
    val oldStart = DeviceReport(old, recordingStarted = true)
    val started = DeviceReport(current, recordingStarted = true)
    val paused = DeviceReport(current, recordingPaused = true)
    val resumed = DeviceReport(current, recordingResumed = true)
    val oldStop = DeviceReport(old, recordingStopped = true)

    check(RecordingClock.next(null, DeviceReport(), now) == null)
    val adopted = checkNotNull(RecordingClock.next(null, paused, now))
    check(adopted.sessionId == current && adopted.paused && adopted.elapsedMillis(now) == 1_000L)
    println("PASS An unrelated event cannot reconstruct a session; a pause with an id can")

    val previous = checkNotNull(RecordingClock.next(null, oldStart, now))
    val running = checkNotNull(RecordingClock.next(previous, started, now))
    check(running.sessionId == current)
    check(RecordingClock.next(running, oldStop, now) == null)
    println("OBSERVED A new start selects its own id, but an older stop clears the current clock")

    val quiet = checkNotNull(RecordingClock.next(running, paused, now + 4_000))
    val repeated = checkNotNull(RecordingClock.next(quiet, started, now + 5_000))
    check(repeated.paused && repeated.elapsedMillis(now + 20_000) == 5_000L)
    println("OBSERVED A repeated start for the same id leaves the shared clock paused")

    val continued = checkNotNull(RecordingClock.next(quiet, resumed, now + 20_000))
    check(!continued.paused && continued.elapsedMillis(now + 23_000) == 8_000L)
    println("PASS Time spent paused is excluded when both pause and resume arrive")

    val resumeOnly = checkNotNull(RecordingClock.next(null, resumed, now + 20_000))
    check(resumeOnly.elapsedMillis(now + 23_000) == 24_000L)
    println("OBSERVED On adoption from resume alone elapsed time includes any unobserved pause")

    check(continued.elapsedMillis(now + 19_000) == 4_000L)
    check(continued.elapsedMillis(now - 20_000) == 0L)
    println("OBSERVED Wall-clock adjustments can move elapsed time backwards")
}
"""

if not jars:
    parser.error("compiler jars are missing")
with tempfile.TemporaryDirectory(prefix="offscribe-recording-state-") as dirname:
    tmp = Path(dirname)
    report_file = tmp / "DeviceReport.kt"
    report_file.write_text(report)
    main = tmp / "Main.kt"
    main.write_text(cases)
    classes = tmp / "classes"
    subprocess.run(
        ["java", "-cp", jars, "org.jetbrains.kotlin.cli.jvm.K2JVMCompiler",
         "-no-stdlib", "-no-reflect", "-cp", jars, str(core / "RecordingClock.kt"),
         str(report_file), str(main), "-d", str(classes)],
        check=True,
    )
    subprocess.run(["java", "-cp", f"{classes}:{jars}", "MainKt"], check=True)
