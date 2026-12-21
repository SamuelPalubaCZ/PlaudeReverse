#!/usr/bin/env python3
"""Check the real Android template's cache resolution and BLE list filtering."""
import argparse
from pathlib import Path
import subprocess
import tempfile

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("sdk", type=Path)
parser.add_argument("jars", type=Path)
args = parser.parse_args()
app = args.sdk / "android/app/src/main/java/com/plaud/template"
store = (app / "storage/RecordingStore.kt").read_text()
sync = (app / "managers/SyncManager.kt").read_text()
start = store.index("    val exportDir: File")
end = store.index("    fun clearAll()", start)
storage = store[start:end]
start = sync.index("        val localSynced = RecordingStore.allFiles.filter", sync.index("    fun handleFileList("))
end = sync.index("        val deviceFiles", start)
filter_queue = sync[start:end]

harness = r"""
import com.plaud.template.models.RecordingFile
import java.io.File

class Context(val cacheDir: File)
object RecordingStore {
    lateinit var appContext: Context
    var allFiles = listOf<RecordingFile>()
    STORAGE
}

fun newIds(sessionIds: List<Long>): List<Long> {
    FILTER_QUEUE
    return newSessionIds
}

fun main(args: Array<String>) {
    val root = File(args.single())
    val cache = File(root, "cache").apply { mkdir() }
    val archive = File(root, "archive").apply { mkdir() }
    RecordingStore.appContext = Context(cache)
    val sdkFile = File(RecordingStore.exportDir, "recording.ogg")
    val bytes = byteArrayOf(79, 103, 103, 83, 8)
    sdkFile.writeBytes(bytes)
    val item = RecordingFile(sessionId = 42, deviceSN = "test", name = "Test",
        duration = 1, createdAt = 42, localPath = sdkFile.absolutePath)
    RecordingStore.allFiles = listOf(item)
    check(item.isSynced && RecordingStore.resolveLocalFile(item) == sdkFile)
    check(newIds(listOf(42L, 43L)) == listOf(43L))
    println("PASS A cache file is readable and the template skips the already synced session")

    val saved = sdkFile.copyTo(File(archive, sdkFile.name))
    check(cache.deleteRecursively())
    check(item.isSynced && RecordingStore.resolveLocalFile(item) == null)
    check(newIds(listOf(42L, 43L)) == listOf(43L))
    println("PASS Removing the cache leaves a stale synced flag and excludes the item from the BLE queue")
    check(saved.readBytes().contentEquals(bytes))
    println("PASS An independent local copy survives cache deletion")
}
"""

with tempfile.TemporaryDirectory(prefix="plaud-template-cache-") as directory:
    tmp = Path(directory)
    main = tmp / "Main.kt"
    main.write_text(harness.replace("STORAGE", storage).replace("FILTER_QUEUE", filter_queue))
    annotation = tmp / "SerializedName.kt"
    annotation.write_text("package com.google.gson.annotations\nannotation class SerializedName(val value: String)\n")
    output = tmp / "check.jar"
    jars = args.jars
    subprocess.run(
        ["java", "-cp", f"{jars}/*", "org.jetbrains.kotlin.cli.jvm.K2JVMCompiler",
         "-no-stdlib", "-no-reflect", "-classpath", str(jars / "kotlin-stdlib-1.9.24.jar"),
         "-d", str(output), str(main), str(annotation), str(app / "models/RecordingFile.kt")],
        check=True,
    )
    subprocess.run(["java", "-cp", f"{jars}/*:{output}", "MainKt", str(tmp)], check=True)
