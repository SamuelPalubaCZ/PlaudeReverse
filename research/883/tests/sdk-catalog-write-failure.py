#!/usr/bin/env python3
"""Exercise completion and local deletion in native SDK template code with temporary files."""
import argparse
from pathlib import Path
import subprocess
import tempfile

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("sdk", type=Path)
parser.add_argument("jars", type=Path)
parser.add_argument("gson", type=Path)
args = parser.parse_args()
ios = args.sdk / "ios/PlaudTemplateApp"
android = args.sdk / "android/app/src/main/java/com/plaud/template"

def member(path, signature):
    source = path.read_text()
    start = source.index(signature)
    end = source.index("\n    }", start)
    return source[start:end + len("\n    }")]

swift_store = ios / "Storage/RecordingStore.swift"
kotlin_store = android / "storage/RecordingStore.kt"
swift = r"""
import Combine
import Foundation

final class RecordingStore {
    static let shared = RecordingStore()
    let storeURL = URL(fileURLWithPath: CommandLine.arguments[1]).appendingPathComponent("ios.json")
    var cache: [RecordingFile] = []
    var allFiles: [RecordingFile] { cache }
    var docsDir: URL { storeURL.deletingLastPathComponent() }
    func diskItems() -> [RecordingFile] { loadFromDisk() }
    STORE_DELETE
    RESOLVE
    MARK_SYNCED
    SAVE
    LOAD
}
final class PlaudDeviceAgent {
    static let shared = PlaudDeviceAgent()
    var deletions: [Int] = []
    func deleteFile(sessionId: Int) { deletions.append(sessionId) }
}
final class SyncManager {
    let filesSubject = CurrentValueSubject<[RecordingFile], Never>([])
    var syncedCount = 0
    func downloadNextFile() {}
    LOCAL_DELETE
    COMPLETE
}
@main
struct Runner {
    static func main() throws {
        let store = RecordingStore.shared
        let agent = PlaudDeviceAgent.shared
        let sync = SyncManager()
        let audio = store.storeURL.deletingLastPathComponent().appendingPathComponent("clip.wav")
        let bytes = Data([1, 2, 3])
        try bytes.write(to: audio)
        let item = RecordingFile(id: "test", sessionId: 42, deviceSN: "synthetic",
                                 name: "test", duration: 1, createdAt: Date())
        store.cache = [item]
        try FileManager.default.createDirectory(at: store.storeURL, withIntermediateDirectories: false)
        sync.handleDownloadComplete(sessionId: 42, outputPath: audio.path)
        precondition(agent.deletions == [42])
        precondition(store.cache.first?.localPath == "clip.wav" && store.diskItems().isEmpty)
        let orphan = try Data(contentsOf: audio)
        precondition(orphan == bytes)
        print("iOS: blocked catalog write still issues a delete request in the fake transport")
        try FileManager.default.removeItem(at: store.storeURL)

        store.cache = []
        sync.handleDownloadComplete(sessionId: 43, outputPath: audio.path)
        precondition(agent.deletions == [42, 43] && store.diskItems().isEmpty)
        print("iOS: absent catalog row still issues a delete request in the fake transport")

        store.cache = [item]
        sync.handleDownloadComplete(sessionId: 42, outputPath: audio.path)
        precondition(store.diskItems().first?.localPath == "clip.wav")
        print("iOS: normal write persists the media path")

        let missing = audio.deletingLastPathComponent().appendingPathComponent("missing.wav")
        precondition(!FileManager.default.fileExists(atPath: missing.path))
        sync.handleDownloadComplete(sessionId: 42, outputPath: missing.path)
        precondition(store.diskItems().first?.localPath == "missing.wav")
        precondition(!FileManager.default.fileExists(atPath: missing.path))
        precondition(agent.deletions == [42, 43, 42, 42])
        print("iOS: a synthetic completion with no media file still persists the path and requests deletion")

        store.markAsSynced(sessionId: 42, localPath: audio.path)
        let current = store.diskItems()[0]
        precondition(current.resolvedLocalURL?.path == audio.path)
        sync.deleteFile(item)
        precondition(store.diskItems().isEmpty && current.resolvedLocalURL?.path == audio.path)
        precondition(agent.deletions == [42, 43, 42, 42])
        print("iOS: local delete using a pre-sync item removes catalog metadata and leaves audio")

        store.cache = [current]
        sync.deleteFile(current)
        precondition(store.diskItems().isEmpty && !FileManager.default.fileExists(atPath: audio.path))
        precondition(agent.deletions == [42, 43, 42, 42])
        print("iOS: local delete with the current item removes metadata and audio")
    }
}
"""

kotlin = r"""
import com.google.gson.Gson
import com.google.gson.reflect.TypeToken
import com.plaud.template.models.RecordingFile
import java.io.File

object RecordingStore {
    val gson = Gson()
    val lock = Any()
    lateinit var catalog: File
    val allFiles: List<RecordingFile> get() = loadFiles()
    val exportDir: File get() = File(catalog.parentFile, "exports")
    fun recordingsFile() = catalog
    STORE_DELETE
    RESOLVE
    MARK_SYNCED
    SAVE
    LOAD
}
class StoreView { var value = listOf<RecordingFile>() }
class FakeScope { fun launch(block: () -> Unit) { block() } }
interface LocalDeletion { fun deleteFile(file: RecordingFile) }
class SyncManager : LocalDeletion {
    val _files = StoreView()
    val scope = FakeScope()
    var syncedCount = 0
    val deletions = mutableListOf<Long>()
    fun audioDurationSec(outputPath: String): Long = File(outputPath).length()
    fun deleteFromDevice(id: Long) { deletions.add(id) }
    fun downloadNextFile() {}
    LOCAL_DELETE
    COMPLETE
}
fun main(args: Array<String>) {
    val root = File(args.single())
    val audio = File(root, "clip.wav").apply { writeBytes(byteArrayOf(1, 2, 3)) }
    val store = RecordingStore
    val sync = SyncManager()
    store.catalog = File(root, "android.json")
    check(store.catalog.mkdir())
    val failed = runCatching { sync.handleDownloadComplete(42, audio.path) }.exceptionOrNull()
    check(failed is java.io.IOException && sync.deletions.isEmpty() && audio.length() == 3L)
    println("Android: blocked catalog write throws before the fake transport receives a delete request")
    check(store.catalog.delete())

    sync.handleDownloadComplete(43, audio.path)
    check(sync.deletions == listOf(43L) && store.allFiles.isEmpty())
    println("Android: absent catalog row still issues a delete request in the fake transport")

    val item = RecordingFile(sessionId = 42, deviceSN = "test", name = "test",
                             duration = 1, createdAt = 42)
    store.catalog.writeText(store.gson.toJson(listOf(item)))
    sync.handleDownloadComplete(42, audio.path)
    check(store.allFiles.single().localPath == audio.path)
    println("Android: normal write persists the media path")

    val missing = File(root, "missing.opus")
    check(!missing.exists())
    sync.handleDownloadComplete(42, missing.path)
    check(missing.isFile && missing.length() == 0L)
    check(store.allFiles.single().let { it.localPath == missing.path && it.duration == 0L })
    check(sync.deletions == listOf(43L, 42L, 42L))
    println("Android: the real Opus repair creates an empty file for a missing path; synthetic completion still persists it and requests deletion")

    store.markAsSynced(42, audio.path, 1)
    val current = store.allFiles.single()
    check(store.resolveLocalFile(current) == audio)
    sync.deleteFile(item)
    check(store.allFiles.isEmpty() && store.resolveLocalFile(current) == audio)
    check(sync.deletions == listOf(43L, 42L, 42L))
    println("Android: local delete using a pre-sync item removes catalog metadata and leaves audio")

    store.catalog.writeText(store.gson.toJson(listOf(current)))
    sync.deleteFile(current)
    check(store.allFiles.isEmpty() && !audio.exists())
    println("Android: local delete with the current direct path removes metadata and audio")

    check(store.exportDir.mkdir())
    val movedAudio = File(store.exportDir, audio.name).apply { writeBytes(byteArrayOf(1, 2, 3)) }
    store.catalog.writeText(store.gson.toJson(listOf(current)))
    check(store.resolveLocalFile(current) == movedAudio)
    sync.deleteFile(current)
    check(store.allFiles.isEmpty() && movedAudio.isFile)
    check(sync.deletions == listOf(43L, 42L, 42L))
    println("Android: local delete leaves audio that the playback resolver finds in the export directory")
}
"""

swift = (swift.replace("MARK_SYNCED", member(swift_store, "    func markAsSynced("))
         .replace("STORE_DELETE", member(swift_store, "    func deleteFile(id:"))
         .replace("RESOLVE", member(swift_store, "    func resolveAbsolutePath("))
         .replace("LOCAL_DELETE", member(ios / "Managers/SyncManager.swift",
                                         "    func deleteFile(_ file: RecordingFile) {"))
         .replace("SAVE", member(swift_store, "    private func saveToDisk()"))
         .replace("LOAD", member(swift_store, "    private func loadFromDisk()"))
         .replace("COMPLETE", member(ios / "Managers/SyncManager.swift", "    func handleDownloadComplete(")))
kotlin = (kotlin.replace("MARK_SYNCED", member(kotlin_store, "    fun markAsSynced("))
          .replace("STORE_DELETE", member(kotlin_store, "    fun deleteFile("))
          .replace("RESOLVE", member(kotlin_store, "    fun resolveLocalFile("))
          .replace("LOCAL_DELETE", member(android / "managers/SyncManager.kt", "    override fun deleteFile("))
          .replace("SAVE", member(kotlin_store, "    private fun saveFiles("))
          .replace("LOAD", member(kotlin_store, "    private fun loadFiles()"))
          .replace("COMPLETE", member(android / "managers/SyncManager.kt", "    fun handleDownloadComplete(")))

with tempfile.TemporaryDirectory(prefix="plaud-catalog-write-") as dirname:
    tmp = Path(dirname)
    evidence = tmp / "evidence"
    evidence.mkdir()
    program = tmp / "Harness.swift"
    program.write_text(swift)
    runner = tmp / "test"
    subprocess.run(["swiftc", "-parse-as-library", str(program),
                    str(ios / "Models/RecordingFile.swift"), "-o", str(runner)], check=True)
    subprocess.run([str(runner), str(evidence)], check=True)

    program = tmp / "Main.kt"
    program.write_text(kotlin)
    stub = tmp / "AppLog.kt"
    stub.write_text("package com.plaud.template.common\n"
                    "object AppLog { fun w(tag: String, message: String, error: Exception? = null) {} }\n")
    output = tmp / "check.jar"
    deps = f"{args.jars / 'kotlin-stdlib-1.9.24.jar'}:{args.gson}"
    subprocess.run(["java", "-cp", f"{args.jars}/*", "org.jetbrains.kotlin.cli.jvm.K2JVMCompiler",
                    "-no-stdlib", "-no-reflect", "-classpath", deps, "-d", str(output),
                    str(program), str(stub), str(android / "common/OpusRepair.kt"),
                    str(android / "models/RecordingFile.kt")], check=True)
    subprocess.run(["java", "-cp", f"{deps}:{output}", "MainKt", str(evidence)], check=True)
