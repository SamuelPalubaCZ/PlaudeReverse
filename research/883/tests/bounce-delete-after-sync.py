"""Run Bounce's completion handlers with an in-memory recorder and store."""
from pathlib import Path
import re
import subprocess
import sys
import tempfile

root = Path(sys.argv[1])
relative_path = "app/Bounce/Device/SyncManager.swift"
source = (root / relative_path).read_text()
names = ("handleDownloadComplete", "handleWiFiExportComplete", "handleWiFiExportFailure", "finishFile")
methods = []
for name in names:
    start = re.search(rf"^    (?:fileprivate |private )?func {name}\(", source, re.M).start()
    end = source.index("\n    }", start) + len("\n    }")
    methods.append(source[start:end])

stubs = r'''
import Foundation

enum DeliverySettings {
    static var deletesFromRecorderAfterSync = true
}

final class FakeRecorder {
    var deleteRequests: [Int] = []
    func deleteFile(sessionId: Int) { deleteRequests.append(sessionId) }
    func deleteFile(_ sessionId: Int, _ mode: Int) { deleteRequests.append(sessionId) }
}
enum PlaudDeviceAgent { static let shared = FakeRecorder() }
enum PlaudWiFiAgent { static let shared = FakeRecorder() }

final class RecordingStore {
    struct Entry { let id: String }
    static let shared = RecordingStore()
    var marks: [(Int, String)] = []
    var entry: Entry? = nil
    func markSynced(sessionId: Int, outputPath: String) {
        marks.append((sessionId, outputPath))
    }
    func recording(sessionId: Int) -> Entry? { entry }
}

final class EventLog {
    var values: [String] = []
    func send(_ value: String) { values.append(value) }
}

final class Harness {
    var syncedCount = 0
    var wifiSyncedCount = 0
    let didSyncSubject = EventLog()
    var nextCalls = 0
    func refreshLibrary() {}
    func downloadNext() { nextCalls += 1 }
    func wifiDownloadNext() { nextCalls += 1 }
'''

cases = r'''
let harness = Harness()
let missingPath = CommandLine.arguments[1]
precondition(!FileManager.default.fileExists(atPath: missingPath))
harness.handleDownloadComplete(sessionId: 101, outputPath: missingPath)
precondition(PlaudDeviceAgent.shared.deleteRequests == [101])
precondition(harness.didSyncSubject.values.isEmpty)
print("BLE completion, no local file and no library entry -> deletion requested")

harness.handleWiFiExportComplete(sessionId: 102, outputPath: missingPath)
precondition(PlaudWiFiAgent.shared.deleteRequests == [102])
precondition(harness.didSyncSubject.values.isEmpty)
print("Wi-Fi completion, no local file and no library entry -> deletion requested")

DeliverySettings.deletesFromRecorderAfterSync = false
harness.handleDownloadComplete(sessionId: 103, outputPath: missingPath)
harness.handleWiFiExportComplete(sessionId: 104, outputPath: missingPath)
precondition(PlaudDeviceAgent.shared.deleteRequests == [101])
precondition(PlaudWiFiAgent.shared.deleteRequests == [102])
print("automatic deletion disabled -> no additional requests")

let countBeforeFailure = harness.wifiSyncedCount
harness.handleWiFiExportFailure(sessionId: 105)
precondition(harness.wifiSyncedCount == countBeforeFailure + 1)
precondition(PlaudWiFiAgent.shared.deleteRequests == [102])
precondition(harness.nextCalls == 5)
print("Wi-Fi export failed -> count advances, no deletion requested")
'''

print(f"{relative_path} · pinned Bounce revision 2412335dfa0a8eae618d5d536e0f78621cdf6976", flush=True)
print("Actual completion methods; local catalogue and both device transports stubbed.", flush=True)
with tempfile.TemporaryDirectory() as folder:
    tmp = Path(folder)
    swift_file = tmp / "main.swift"
    swift_file.write_text(stubs + "\n".join(methods) + "\n}\n" + cases)
    subprocess.run(["swift", str(swift_file), str(tmp / "nonexistent.mp3")], check=True)
