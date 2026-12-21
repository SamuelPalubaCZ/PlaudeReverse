"""Run the pinned Bounce BLE export callbacks with synthetic transfers."""
from pathlib import Path
import hashlib
import re
import subprocess
import sys
import tempfile

source_file = Path(sys.argv[1]) / "app/Bounce/Device/SyncManager.swift"
source_bytes = source_file.read_bytes()
expected_hash = "2cfa839f2a3f37bb391270fa4ec7bc93e4cd0a2c9a24fe4905c246b9121a6f5e"
if hashlib.sha256(source_bytes).hexdigest() != expected_hash:
    sys.exit("Use SyncManager.swift from pinned Bounce revision 2412335dfa0a8eae618d5d536e0f78621cdf6976")
source = source_bytes.decode()
names = ("stopSync", "downloadNext", "handleDownloadComplete", "finishFile",
         "onComplete", "onError")
methods = []
for name in names:
    start = re.search(rf"^    (?:fileprivate |private )?func {name}\(", source, re.M).start()
    end = source.index("\n    }", start) + len("\n    }")
    methods.append(source[start:end])

stubs = r'''
import Foundation

struct RemoteFile {
    let sessionId: Int
    let sizeBytes = 32000
}

struct SyncProgress {
    let totalFiles: Int
    let syncedFiles: Int
    let currentFileName: String?
}

enum State {
    case idle, completed, syncing(SyncProgress), failed(String)
    var isWiFi: Bool { false }
}

final class StateLog {
    var value: State = .idle
    func send(_ state: State) { value = state }
}

final class RecordingStore {
    struct Entry {
        let id: String
        let displayTitle: String
    }
    static let shared = RecordingStore()
    let audioDirectory = URL(fileURLWithPath: "/synthetic")
    var stored: [Int: String] = [:]
    func markSynced(sessionId: Int, outputPath: String) { stored[sessionId] = outputPath }
    func recording(sessionId: Int) -> Entry? {
        Entry(id: String(sessionId), displayTitle: "Synthetic")
    }
}

final class FakeRecorder {
    var requested: [Int] = []
    var stopCount = 0
    func stopDownloadFile() { stopCount += 1 }
    func deleteFile(sessionId: Int) { preconditionFailure("Deletion is disabled") }
    func exportAudio(sessionId: Int, outputDir: String, format: String, channels: Int, callback: Harness) {
        requested.append(sessionId)
    }
}

enum PlaudDeviceAgent { static let shared = FakeRecorder() }
enum DeliverySettings { static let deletesFromRecorderAfterSync = false }
enum DeviceManager {
    static let shared = DeviceManagerStub()
}
final class DeviceManagerStub { func refreshStorage() {} }

final class EventLog { func send(_ id: String) {} }

final class Harness {
    static let exportFormat = "mp3"
    var pendingDownloads: [RemoteFile] = []
    var currentFileSize = 0
    var currentSessionId: Int?
    var lastProgressAt: Date?
    var lastProgressBytes: Double = 0
    var refusedDeletes: Set<Int> = []
    var retriedDeletes: Set<Int> = []
    var totalToSync = 0
    var syncedCount = 0
    var expectingWiFiCallbacks = false
    var isWiFiConnecting = false
    let stateSubject = StateLog()
    var state: State { stateSubject.value }
    let didSyncSubject = EventLog()
    func refreshLibrary() {}
    func retryRefusedDeletes() {}
    func start(_ sessionId: Int) {
        pendingDownloads = [RemoteFile(sessionId: sessionId)]
        totalToSync = pendingDownloads.count
        syncedCount = 0
        downloadNext()
    }
'''

cases = r'''
func drainMainQueue() {
    var drained = false
    DispatchQueue.main.async { drained = true }
    let deadline = Date().addingTimeInterval(2)
    while !drained && Date() < deadline {
        RunLoop.current.run(until: Date().addingTimeInterval(0.01))
    }
    precondition(drained)
}

let harness = Harness()
let store = RecordingStore.shared
harness.start(101)
harness.stopSync()
guard case .idle = harness.state else { fatalError("Stop did not set idle") }
harness.onComplete(outputPath: "/synthetic/101.mp3")
drainMainQueue()
precondition(store.stored[101] == "/synthetic/101.mp3")
guard case .completed = harness.state else { fatalError("Unexpected post-stop state") }
print("Late synthetic completion after stop: recorded session 101 and switched idle to completed")

harness.start(201)
harness.stopSync()
harness.start(202)
harness.onComplete(outputPath: "/synthetic/201.mp3")
drainMainQueue()
precondition(store.stored[201] == nil)
precondition(store.stored[202] == "/synthetic/201.mp3")
harness.onComplete(outputPath: "/synthetic/202.mp3")
drainMainQueue()
precondition(store.stored[202] == "/synthetic/201.mp3")
print("Late synthetic completion after restart: session 202 received the path for 201 and ignored its own completion")

harness.start(301)
harness.stopSync()
harness.start(302)
harness.onError("synthetic earlier error")
drainMainQueue()
guard case .failed = harness.state else { fatalError("Expected failed") }
precondition(harness.currentSessionId == nil)
harness.onComplete(outputPath: "/synthetic/302.mp3")
drainMainQueue()
precondition(store.stored[302] == nil)
precondition(PlaudDeviceAgent.shared.requested == [101, 201, 202, 301, 302])
precondition(PlaudDeviceAgent.shared.stopCount == 3)
print("Late synthetic error after restart: cleared session 302 and ignored its following completion")
'''

print("Pinned Bounce 2412335dfa0a8eae618d5d536e0f78621cdf6976, original export and cancellation methods.", flush=True)
print("Synthetic SDK and store, genuine DispatchQueue.main, recorder deletion disabled.", flush=True)
with tempfile.TemporaryDirectory() as work:
    script = Path(work) / "main.swift"
    script.write_text(stubs + "\n".join(methods) + "\n}\n" + cases)
    subprocess.run(["swift", str(script)], check=True)
