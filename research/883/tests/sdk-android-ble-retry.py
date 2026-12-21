"""Exercise the Android SDK sample's BLE queue and relisting on the JVM."""
from pathlib import Path
import subprocess
import sys
import tempfile

root = Path(sys.argv[1]).resolve()
package = root / "Plaud-AI/plaud-sdk-public/android/app/src/main/java/com/plaud/template"
sync = (package / "managers/SyncManager.kt").read_text()
store = (package / "storage/RecordingStore.kt").read_text()
recording = (package / "models/RecordingFile.kt").read_text()
classpath = ":".join(str(path) for path in sorted((root / "jars").glob("*.jar")))

listing = sync[sync.index("    fun handleFileList("):sync.index("    fun handleDownloadProgress(")]
download = sync[sync.index("    private fun downloadNextFile()"):sync.index("\n}\n", sync.index("    private fun downloadNextFile()"))]
complete = sync[sync.index("    fun handleDownloadComplete("):sync.index("    /** Delete the file from the device only")]
resolve = store[store.index("    fun resolveLocalFile("):store.index("    fun clearAll()")]
is_synced = recording[recording.index("    val isSynced:"):recording.rindex("}")]

header = """
import java.io.File
import java.util.UUID

data class RecordingFile(
    val id: String, val sessionId: Long, val deviceSN: String, val name: String,
    val duration: Long, val createdAt: Long, var syncedAt: Long?, var localPath: String?,
    val summaryText: String?, val transcriptJSON: String?
) {
""" + is_synced + """
}

object AppLog {
    fun i(tag: String, msg: String) {}
    fun e(tag: String, msg: String) {}
}

object sdk {
    object audio {
        enum class ExportStage { TRANSCODING }
    }
}

object com {
    object plaud {
        object template {
            object common {
                object OpusRepair { fun repairIfNeeded(path: String) {} }
            }
        }
    }
}

object AudioExporter {
    interface ExportCallback {
        fun onProgress(progress: Int, message: String)
        fun onStageChanged(stage: sdk.audio.ExportStage)
        fun onComplete(outputFile: File)
        fun onError(error: String)
    }
}

object RecordingStore {
    var allFiles = emptyList<RecordingFile>()
    lateinit var exportDir: File
    object Format {
        val rawValue = "test"
        fun toSdkFormat() = 0
    }
    val audioExportFormat = Format
    fun replaceAllFiles(files: List<RecordingFile>) { allFiles = files }
    fun markAsSynced(id: Long, path: String, duration: Long) {
        val row = allFiles.first { it.sessionId == id }
        row.localPath = path
        row.syncedAt = 1L
    }
""" + resolve + """
}

object PlaudDeviceAgent {
    val attempts = mutableListOf<Long>()
    lateinit var callback: AudioExporter.ExportCallback
    fun exportAudio(sessionId: Long, outputDir: File, format: Int, channels: Int, callback: AudioExporter.ExportCallback) {
        attempts.add(sessionId)
        this.callback = callback
    }
}

sealed class SyncState {
    object Idle : SyncState()
    object Completed : SyncState()
    data class Syncing(val progress: SyncProgress) : SyncState()
}

data class SyncProgress(val totalFiles: Int, val syncedFiles: Int, val currentFileName: String?)
data class Box<T>(var value: T)
object Scope { fun launch(block: () -> Unit) = block() }

class Scenario {
    val TAG = "test"
    val scope = Scope
    val _files = Box(emptyList<RecordingFile>())
    val _state = Box<SyncState>(SyncState.Idle)
    var silentFetch = false
    val pendingSessionIds = mutableListOf<Long>()
    var totalToSync = 0
    var syncedCount = 0
    var lastProgressUpdate = 0
    var lastProgressBytes = 0.0
    var bleExportStage: sdk.audio.ExportStage? = null
    val deleted = mutableListOf<Long>()
    fun resumeDeferredWiFiTransferIfNeeded() {}
    fun handleDownloadProgress(id: Int, progress: Int) {}
    fun audioDurationSec(path: String) = 0L
    fun deleteFromDevice(id: Long) { deleted.add(id) }
"""
test = """
}

fun main(args: Array<String>) {
    RecordingStore.exportDir = File(args[0])
    val sync = Scenario()
    val both = listOf(101L, 102L)
    val d = listOf(1000L, 1000L)
    val sizes = listOf(42, 43)
    val sns = listOf("test", "test")
    sync.handleFileList(both, d, sizes, sns)
    check(PlaudDeviceAgent.attempts == listOf(101L))
    PlaudDeviceAgent.callback.onError("simulated failure")
    check(PlaudDeviceAgent.attempts == both)
    check((sync._state.value as SyncState.Syncing).progress.syncedFiles == 1)
    PlaudDeviceAgent.callback.onError("simulated failure")
    check(sync._state.value == SyncState.Completed && sync.syncedCount == 2)
    check(RecordingStore.allFiles.none { it.isSynced } && sync.deleted.isEmpty())
    println("PASS: two failed exports count as two processed and yield Completed with no local audio")
    sync.silentFetch = true
    sync.handleFileList(both, d, sizes, sns)
    check(sync._state.value == SyncState.Idle && PlaudDeviceAgent.attempts == both)
    println("PASS: silent refresh exposes placeholders without retrying exports")
    sync.handleFileList(both, d, sizes, sns)
    check(PlaudDeviceAgent.attempts == both + 101L)
    println("PASS: explicit listing queues the unfinished file again")
    val missing = File(RecordingStore.exportDir, "missing.opus").path
    PlaudDeviceAgent.callback.onComplete(File(missing))
    val stale = RecordingStore.allFiles.first { it.sessionId == 101L }
    check(stale.isSynced && RecordingStore.resolveLocalFile(stale) == null)
    check(sync.deleted == listOf(101L))
    println("PASS: completion with a missing path still requests recorder-side deletion")
    PlaudDeviceAgent.callback.onError("simulated failure")
    PlaudDeviceAgent.attempts.clear()
    sync.handleFileList(both, d, sizes, sns)
    check(PlaudDeviceAgent.attempts == listOf(102L))
    println("PASS: stale localPath hides a missing file from retry on a subsequent explicit listing")
}
"""
with tempfile.TemporaryDirectory() as work:
    temp = Path(work)
    main = temp / "Main.kt"
    main.write_text(header + listing + complete + download + test)
    classes = temp / "classes"
    subprocess.run(
        ["java", "-cp", classpath, "org.jetbrains.kotlin.cli.jvm.K2JVMCompiler",
         "-nowarn", "-no-stdlib", "-no-reflect", "-cp", classpath, str(main), "-d", str(classes)],
        check=True,
    )
    subprocess.run(["java", "-cp", f"{classes}:{classpath}", "MainKt", str(temp)], check=True)
