#!/usr/bin/env python3
"""Exercise the Android template's recording rollover, lists and timestamps."""
import argparse
from pathlib import Path
import subprocess
import tempfile

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("sdk", type=Path)
parser.add_argument("jars", type=Path)
parser.add_argument("gson", type=Path)
args = parser.parse_args()
app = args.sdk / "android/app/src/main/java/com/plaud/template"


def member(file, signature):
    source = (app / "managers" / file).read_text()
    start = source.index(signature)
    end = source.index("\n    }", start) + len("\n    }")
    return source[start:end]


runner = r"""
import com.plaud.template.models.*
import com.plaud.template.storage.RecordingStore
import kotlinx.coroutines.*
import kotlinx.coroutines.flow.MutableStateFlow
import java.util.UUID

object AppLog {
    fun i(tag: String, message: String) {}
}
class RecordingManager(private val scope: CoroutineScope) {
    private val _state = MutableStateFlow<RecordingState>(RecordingState.Idle)
    val state get() = _state.value
    private var currentSessionId = -1L
    fun startWaveformTimer() {}
    fun stopWaveformTimer() {}
    RECORD_START
    RECORD_STOP
}
interface FileSync {
    fun startSync()
    fun fetchFileList()
}
interface IWifiTransferAgent {
    data class WifiFileInfo(val sessionId: Long, val duration: Long, val timestamp: Long)
}
class SyncManager(private val scope: CoroutineScope) : FileSync {
    companion object {
        const val TAG = "Synthetic"
        lateinit var shared: SyncManager
    }
    private val _state = MutableStateFlow<SyncState>(SyncState.Idle)
    val state get() = _state.value
    private val _files = MutableStateFlow<List<RecordingFile>>(emptyList())
    private var silentFetch = false
    private var pendingSessionIds = mutableListOf<Long>()
    private var totalToSync = 0
    private var syncedCount = 0
    var stateAtRequest: () -> Long? = { null }
    val observedSessions = mutableListOf<Long?>()
    val downloads = mutableListOf<Long>()
    fun queryDeviceFileList() { observedSessions += stateAtRequest() }
    fun downloadNextFile() { downloads += pendingSessionIds }
    SYNC_FETCH
    SYNC_START
    SYNC_FILES
    WIFI_FILES
    fun registerWifiFile(sessionId: Long, timestamp: Long) {
        registerWifiFiles(listOf(IWifiTransferAgent.WifiFileInfo(sessionId, 4000, timestamp)))
    }
}

fun main() = runBlocking {
    val record = RecordingManager(this)
    val sync = SyncManager(this)
    SyncManager.shared = sync
    sync.stateAtRequest = { record.state.currentSessionId }
    val old = 101
    val next = 102
    fun listOldFile() = sync.handleFileList(listOf(old.toLong()), listOf(1000L), listOf(4000), listOf("test"))

    record.handleRecordStart(old, old)
    yield()
    record.handleRecordStop(old)
    yield()
    record.handleRecordStart(next, next)
    yield()
    check(record.state.currentSessionId == next.toLong())
    delay(1100)
    check(sync.observedSessions == listOf(next.toLong()))
    listOldFile()
    yield()
    check(sync.downloads == listOf(old.toLong()) && record.state.currentSessionId == next.toLong())
    println("PASS Ordered rollover: delayed auto-sync queues the old file while the next session is running")

    RecordingStore.isAutoSyncEnabled = false
    sync.observedSessions.clear()
    sync.downloads.clear()
    record.handleRecordStop(old)
    yield()
    check(record.state === RecordingState.Idle)
    record.handleRecordStop(old)
    yield()
    delay(1100)
    listOldFile()
    yield()
    check(sync.observedSessions == listOf(null) && sync.downloads.isEmpty())
    println("PASS Late stop clears the new session; auto-sync off refreshes without downloading and ignores a duplicate when idle")

    sync.observedSessions.clear()
    sync.startSync()
    check(sync.state.isActive)
    sync.fetchFileList()
    check(sync.observedSessions.size == 2)
    listOldFile()
    yield()
    check(sync.state === SyncState.Idle && sync.downloads.isEmpty())
    listOldFile()
    yield()
    check(sync.downloads == listOf(old.toLong()))
    println("PASS Overlapping list requests: silent mode consumes the active reply; the next reply queues an export")

    val exporting = SyncManager(this)
    fun deliverExportList() =
        exporting.handleFileList(listOf(old.toLong()), listOf(1000L), listOf(4000), listOf("test"))
    exporting.startSync()
    deliverExportList()
    yield()
    check(exporting.state.isActive && exporting.downloads == listOf(old.toLong()))
    // The fake transfer stays open; no completion reaches the app.
    exporting.fetchFileList()
    deliverExportList()
    yield()
    check(exporting.state === SyncState.Idle && exporting.downloads == listOf(old.toLong()))
    exporting.startSync()
    deliverExportList()
    yield()
    check(exporting.downloads == listOf(old.toLong(), old.toLong()))
    println("PASS Silent refresh reports idle during an unfinished export, allowing a second start for the same file")

    val sessionId = 1_798_000_000L
    val timestamp = sessionId + 86_400L
    RecordingStore.allFiles = emptyList()
    val metadata = SyncManager(this)
    metadata.handleFileList(listOf(sessionId), listOf(4000L), listOf(4000), listOf("test"))
    val ble = RecordingStore.allFiles.single()
    metadata.registerWifiFile(sessionId, timestamp)
    val wifi = RecordingStore.allFiles.single()
    check(ble.sessionId == wifi.sessionId && ble.duration == wifi.duration)
    check(ble.createdAt == sessionId * 1000 && wifi.createdAt == timestamp * 1000)
    println("PASS Android BLE and Wi-Fi can assign different recording dates to the same session")

    metadata.registerWifiFile(sessionId, 0)
    check(RecordingStore.allFiles.single().createdAt == ble.createdAt)
    RecordingStore.allFiles = listOf(ble.copy(syncedAt = timestamp * 1000))
    metadata.registerWifiFile(sessionId, timestamp)
    check(RecordingStore.allFiles.single().createdAt == ble.createdAt)
    println("PASS Android Wi-Fi falls back to the session ID for zero and preserves a previously synced item")
}
"""

stub = """
package com.plaud.template.storage

import com.plaud.template.models.RecordingFile

object RecordingStore {
    var isAutoSyncEnabled = true
    val lastConnectedDeviceSN = "test"
    var allFiles = emptyList<RecordingFile>()
    fun replaceAllFiles(files: List<RecordingFile>) { allFiles = files }
}
"""
replacements = {
    "RECORD_START": member("RecordingManager.kt", "    fun handleRecordStart("),
    "RECORD_STOP": member("RecordingManager.kt", "    fun handleRecordStop("),
    "SYNC_FETCH": member("SyncManager.kt", "    override fun fetchFileList() {"),
    "SYNC_START": member("SyncManager.kt", "    override fun startSync() {"),
    "SYNC_FILES": member("SyncManager.kt", "    fun handleFileList("),
    "WIFI_FILES": member("SyncManager.kt", "    private fun registerWifiFiles("),
}
for marker, function in replacements.items():
    runner = runner.replace(marker, function)

with tempfile.TemporaryDirectory(prefix="plaud-android-rollover-") as directory:
    path = Path(directory)
    source = path / "Main.kt"
    source.write_text(runner)
    store = path / "RecordingStore.kt"
    store.write_text(stub)
    models = [app / "models" / f"{name}.kt" for name in
              ("RecordingState", "RecordingFile", "SyncState", "SyncProgress")]
    dependencies = ":".join(map(str, (args.jars / "kotlin-stdlib-1.9.24.jar",
                                      args.jars / "kotlinx-coroutines-core-jvm-1.8.1.jar", args.gson)))
    output = path / "check.jar"
    subprocess.run(["java", "-cp", f"{args.jars}/*", "org.jetbrains.kotlin.cli.jvm.K2JVMCompiler",
                    "-nowarn", "-no-stdlib", "-no-reflect", "-classpath", dependencies,
                    "-d", str(output), str(source), str(store), *map(str, models)], check=True)
    subprocess.run(["java", "-cp", f"{dependencies}:{output}", "MainKt"], check=True, timeout=10)
