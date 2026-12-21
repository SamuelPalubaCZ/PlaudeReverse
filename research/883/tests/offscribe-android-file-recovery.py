"""Replay interrupted downloads, stale fragments and clock changes with Offscribe Android file methods."""
from pathlib import Path
import subprocess
import sys
import tempfile

repo, jars = (Path(arg).resolve() for arg in sys.argv[1:])
core = repo / "shared/src/commonMain/kotlin/de/offscribe/core/plaud"
android = repo / "androidApp/src/main/kotlin/de/offscribe/android/plaud/PlaudRecordingFiles.kt"
source = android.read_text()
responses = (core / "PlaudResponses.kt").read_text()

def section(text, start, end):
    offset = text.index(start)
    return text[offset:text.index(end, offset)]

disk = section(source, "class PlaudRecordingFiles(", "    companion object {")
recordings = core.parent / "recording/Recordings.kt"
recording = section(responses, "data class DeviceRecording(", "/** Collects")

harness = r"""
package de.offscribe.core.plaud

import java.io.File
import java.io.FileOutputStream
import java.io.IOException
import java.time.Instant
import java.time.ZoneId
import java.util.TimeZone
import kotlinx.coroutines.runBlocking
import de.offscribe.core.recording.RecordingInfo
import de.offscribe.core.recording.RecordingFiles
import de.offscribe.core.recording.RecordingSource
import de.offscribe.core.recording.RecordingTitles

class RecordingStore(private val root: File) {
    private val rows = mutableListOf<Pair<File, RecordingInfo>>()
    private var deleted = DeletedPlaudRecordings.EMPTY
    fun allPlaudInfos() = rows.toList()
    fun create(info: RecordingInfo): File {
        val folder = File(root, "${rows.size}-${info.id}").apply { check(mkdir()) }
        rows += folder to info
        return folder
    }
    fun updateDeletedPlaud(update: (DeletedPlaudRecordings) -> DeletedPlaudRecordings) {
        deleted = update(deleted)
    }
}

class PlaudProtocolException(message: String) : IOException(message)

class PlaudClient(
    val contents: Map<Long, ByteArray>,
    var disconnectAfterFirstWrite: Boolean = false,
) {
    val requests = mutableListOf<Pair<Long, Long>>()

    suspend fun download(
        recording: DeviceRecording,
        append: suspend (Long, ByteArray) -> Unit,
        start: Long,
        progress: (Long, Long) -> Unit,
    ): Int {
        requests += recording.sessionId to start
        val data = contents.getValue(recording.sessionId)
        for (index in start.toInt() until data.size) {
            append(index.toLong(), byteArrayOf(data[index]))
            progress(index + 1L, data.size.toLong())
            if (disconnectAfterFirstWrite) throw IOException("Synthetic transport interruption")
        }
        return 0
    }
}
"""

tests = r"""
    companion object { const val CHECK_VALUE_FILE = "plaud-pruefwert.txt" }
}

fun main(args: Array<String>) = runBlocking {
    val serial = "0000000000000883"
    val catalog = RecordingStore(File(args.single()))
    val first = DeviceRecording(100, 4, 0, 0)
    val second = DeviceRecording(101, 2, 0, 0)
    val firstBytes = byteArrayOf(21, 22, 23, 24)
    val secondBytes = byteArrayOf(31, 32)
    val contents = mapOf(first.sessionId to firstBytes, second.sessionId to secondBytes)
    val interruptedClient = PlaudClient(contents, disconnectAfterFirstWrite = true)
    val before = PlaudRecordingFiles(catalog)
    val failed = PlaudSync(interruptedClient, serial, before).download(listOf(first, second))
    check(failed.single() is PlaudSync.Outcome.Failed)
    check(interruptedClient.requests == listOf(first.sessionId to 0L))
    val firstFolder = checkNotNull(before.folder(serial, first.sessionId))
    before.closeOutput()
    check(File(firstFolder, RecordingFiles.PLAUD_PARTIAL).readBytes().contentEquals(byteArrayOf(21)))
    println("PASS interrupted Android file write survives closing; the next recording is not requested")

    val after = PlaudRecordingFiles(catalog)
    check(after.partialLength(serial, first) == 1L)
    val badOffset = runCatching { after.append(serial, first, 0, byteArrayOf(99)) }
    check(badOffset.exceptionOrNull() is IllegalStateException)
    after.closeOutput()
    val resumedClient = PlaudClient(contents)
    val resumed = PlaudSync(resumedClient, serial, after)
    val downloaded = resumed.download(resumed.pending(listOf(first, second)))
    check(downloaded.map { (it as PlaudSync.Outcome.Downloaded).resumedFrom } == listOf(1L, 0L))
    check(resumedClient.requests == listOf(first.sessionId to 1L, second.sessionId to 0L))
    check(File(firstFolder, RecordingFiles.PLAUD_ORIGINAL).readBytes().contentEquals(firstBytes))
    val secondFolder = checkNotNull(after.folder(serial, second.sessionId))
    check(File(secondFolder, RecordingFiles.PLAUD_ORIGINAL).readBytes().contentEquals(secondBytes))
    check(!File(firstFolder, RecordingFiles.PLAUD_PARTIAL).exists())
    println("PASS a recreated Android file store rejects the wrong offset, then resumes at 1 byte")

    val success = DeviceRecording(102, 2, 0, 0)
    val successFolder = catalog.create(RecordingInfo(
        RecordingFiles.createId(2026, 12, 20, 12, 0, 0), RecordingSource.PLAUD,
        "Synthetic failure case", success.sessionId * 1000, serial, success.sessionId,
    ))
    val blockedSidecar = File(successFolder, PlaudRecordingFiles.CHECK_VALUE_FILE)
    check(blockedSidecar.mkdir())
    val client = PlaudClient(mapOf(success.sessionId to secondBytes))
    val finalStore = PlaudRecordingFiles(catalog)
    val sync = PlaudSync(client, serial, finalStore)
    check(sync.download(listOf(success)).single() is PlaudSync.Outcome.Failed)
    check(File(successFolder, RecordingFiles.PLAUD_ORIGINAL).readBytes().contentEquals(secondBytes))
    check(sync.pending(listOf(success)).isEmpty())
    println("PASS sidecar write failure reports a failed run after the original is already stored")
    println("PASS the next queue skips the completed original despite the preceding failure")

    val currentBytes = byteArrayOf(61, 62, 63, 64)
    for ((index, staleBytes) in listOf(
        byteArrayOf(11, 12),
        byteArrayOf(11, 12, 13, 14),
        byteArrayOf(11, 12, 13, 14, 15),
    ).withIndex()) {
        val oldListing = DeviceRecording(200L + index, staleBytes.size.toLong(), 0, 0)
        val newListing = oldListing.copy(sizeBytes = currentBytes.size.toLong(), scene = 1)
        val previousStore = PlaudRecordingFiles(catalog)
        previousStore.append(serial, oldListing, 0, staleBytes)
        previousStore.closeOutput()
        val replacementTransport = PlaudClient(mapOf(newListing.sessionId to currentBytes))
        val reopened = PlaudRecordingFiles(catalog)
        val recovery = PlaudSync(replacementTransport, serial, reopened)
        val outcome = recovery.download(recovery.pending(listOf(newListing))).single()
            as PlaudSync.Outcome.Downloaded
        val directory = checkNotNull(reopened.folder(serial, newListing.sessionId))
        val original = File(directory, RecordingFiles.PLAUD_ORIGINAL).readBytes()
        when (index) {
            0 -> {
                check(outcome.resumedFrom == 2L)
                check(replacementTransport.requests == listOf(newListing.sessionId to 2L))
                check(original.contentEquals(byteArrayOf(11, 12, 63, 64)))
                println("PASS a shorter stale fragment is combined with the new suffix for the same recording identity")
            }
            1 -> {
                check(outcome.resumedFrom == 4L && outcome.tailCheck == null)
                check(replacementTransport.requests.isEmpty())
                check(original.contentEquals(staleBytes))
                println("PASS a same-size stale fragment is promoted without requesting any bytes")
            }
            2 -> {
                check(outcome.resumedFrom == 0L)
                check(replacementTransport.requests == listOf(newListing.sessionId to 0L))
                check(original.contentEquals(currentBytes))
                println("PASS an oversized stale fragment is discarded and the current data arrives from offset zero")
            }
        }
    }

    val utcInstant = Instant.parse("2026-12-20T00:15:00Z").epochSecond
    val clip = DeviceRecording(utcInstant, 1, 0, 0)
    val recordingBeforeTravel = PlaudRecordingFiles(catalog)
    TimeZone.setDefault(TimeZone.getTimeZone("Europe/Prague"))
    recordingBeforeTravel.append(serial, clip, 0, byteArrayOf(52))
    recordingBeforeTravel.closeOutput()
    val onPrague = checkNotNull(recordingBeforeTravel.folder(serial, utcInstant))
    val metadataInPrague = catalog.allPlaudInfos().first { it.first == onPrague }.second
    check(metadataInPrague.startedAtMillis == utcInstant * 1000)
    check(metadataInPrague.title == "Plaud 20.12.2026, 01:15")

    TimeZone.setDefault(TimeZone.getTimeZone("America/St_Johns"))
    val afterTravel = PlaudRecordingFiles(catalog)
    check(afterTravel.folder(serial, utcInstant) == onPrague)
    check(afterTravel.partialLength(serial, clip) == 1L)
    check(metadataInPrague.title == "Plaud 20.12.2026, 01:15")

    val emptyCatalog = RecordingStore(File(args.single(), "elsewhere").apply { check(mkdir()) })
    val importedElsewhere = PlaudRecordingFiles(emptyCatalog)
    importedElsewhere.append(serial, clip, 0, byteArrayOf(52))
    importedElsewhere.closeOutput()
    val there = emptyCatalog.allPlaudInfos().single().second
    check(there.startedAtMillis == metadataInPrague.startedAtMillis)
    check(there.plaudSessionId == metadataInPrague.plaudSessionId)
    check(there.title == "Plaud 19.12.2026, 20:45")
    println("PASS same UTC instant, Prague title 20.12.2026 01:15 and St. John's title 19.12.2026 20:45; reopening retains the old path")

    TimeZone.setDefault(TimeZone.getTimeZone("Europe/Prague"))
    val firstFold = Instant.parse("2026-10-25T00:30:00Z").epochSecond
    val secondFold = Instant.parse("2026-10-25T01:30:00Z").epochSecond
    for (timestamp in listOf(firstFold, secondFold)) {
        afterTravel.append(serial, DeviceRecording(timestamp, 1, 0, 0), 0, byteArrayOf(21))
        afterTravel.closeOutput()
    }
    val repeatedClockHour = catalog.allPlaudInfos().map { it.second }.filter {
        it.plaudSessionId in setOf(firstFold, secondFold)
    }
    check(repeatedClockHour.map { it.title }.distinct() == listOf("Plaud 25.10.2026, 02:30"))
    check(repeatedClockHour.all { it.id.startsWith("20261025-023000-") })
    check(repeatedClockHour[1].startedAtMillis - repeatedClockHour[0].startedAtMillis == 3_600_000L)
    check(afterTravel.folder(serial, firstFold) != afterTravel.folder(serial, secondFold))
    println("PASS Prague DST rollback yields equal titles at 02:30; the two sessions remain one hour apart and have separate paths")

}
"""

with tempfile.TemporaryDirectory() as work:
    directory = Path(work)
    fixture = directory / "Replay.kt"
    fixture.write_text(harness + recording + disk + tests)
    metadata = directory / "Recordings.kt"
    metadata.write_text(recordings.read_text().split("object RecordingInfoCodec", 1)[0]
                        .replace("import de.offscribe.core.asr.TranscriptSegment\n", ""))
    output = directory / "replay.jar"
    deps = ":".join(str(jars / name) for name in (
        "kotlin-stdlib-1.9.24.jar", "kotlinx-coroutines-core-jvm-1.8.1.jar",
    ))
    subprocess.run([
        "java", "-cp", f"{jars}/*", "org.jetbrains.kotlin.cli.jvm.K2JVMCompiler",
        "-no-stdlib", "-no-reflect", "-classpath", deps, "-d", str(output),
        str(fixture), str(metadata), str(core / "PlaudSync.kt"), str(core / "DeletedPlaudRecordings.kt"),
    ], check=True)
    subprocess.run([
        "java", "-cp", f"{output}:{deps}", "de.offscribe.core.plaud.ReplayKt", work,
    ], check=True)
