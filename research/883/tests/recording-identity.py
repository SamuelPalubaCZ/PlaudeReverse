#!/usr/bin/env python3
"""Exercise original library matching with two synthetic recorders sharing a session ID."""
import argparse
from pathlib import Path
import subprocess
import tempfile

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("sdk", type=Path)
parser.add_argument("bounce", type=Path)
args = parser.parse_args()
app = args.sdk / "ios/PlaudTemplateApp"
sync = (app / "Managers/SyncManager.swift").read_text()
store = (app / "Storage/RecordingStore.swift").read_text()
model = (app / "Models/RecordingFile.swift").read_text()
bounce = args.bounce / "app/Bounce/Storage/RecordingIndex.swift"

start = sync.index("        let localSynced =")
end = sync.index("        AppLog.log", start)
merge = sync[start:end]
start = store.index("    func markAsSynced(")
end = store.index("\n    }", start) + len("\n    }")
mark = store[start:end]
model = model.split("\nextension RecordingFile", 1)[0]

harness = r"""
import Foundation

struct Recording: Equatable {
    let id: String
    let sessionId: Int
    let deviceSN: String
    let createdAt: Date
    var audioFilename: String? = nil
}

struct BleFile {
    let sessionId: Int
    let sn: String
    func duration() -> Int { 1000 }
}

extension RecordingFile {
    static let defaultName = "Untitled"
}

final class RecordingStore {
    static let shared = RecordingStore()
    var cache: [RecordingFile] = []
    var allFiles: [RecordingFile] { cache }
    func saveToDisk() {}
    func replaceAllFiles(_ files: [RecordingFile]) { cache = files }
    MARK_SYNC
}

func reconcile(_ bleFiles: [BleFile]) -> [BleFile] {
    MERGE
    return newFiles
}

let id = 1_800_000_000
let date = Date(timeIntervalSince1970: Double(id))
let oldLocal = RecordingFile(id: "first", sessionId: id, deviceSN: "fixture-A",
    name: "First", duration: 1, createdAt: date, syncedAt: date, localPath: "a.ogg",
    summaryText: nil, transcriptJSON: nil)
let fresh = BleFile(sessionId: id, sn: "fixture-B")
RecordingStore.shared.cache = [oldLocal]
let queued = reconcile([fresh])
precondition(queued.count == 1 && queued.first?.sn == "fixture-B")
precondition(RecordingStore.shared.cache.count == 1)
precondition(RecordingStore.shared.cache.first?.deviceSN == "fixture-A")
print("PASS iOS SDK template queues the second recorder but drops its local placeholder")

RecordingStore.shared.markAsSynced(sessionId: id, localPath: "/synthetic/b.ogg")
precondition(RecordingStore.shared.cache.first?.deviceSN == "fixture-A")
precondition(RecordingStore.shared.cache.first?.localPath == "b.ogg")
print("PASS A simulated completion updates the first recorder's existing row")

let first = Recording(id: "first", sessionId: id, deviceSN: "fixture-A", createdAt: date)
let second = Recording(id: "second", sessionId: id, deviceSN: "fixture-B", createdAt: date)
var index = RecordingIndex([first])
precondition(index.add([second]).isEmpty)
precondition(index.recording(sessionId: id)?.deviceSN == "fixture-A")
print("PASS Bounce index add skips the distinct record from the second recorder")

index.replaceAll([first, second])
precondition(index.count == 2 && index.recording(sessionId: id)?.deviceSN == "fixture-B")
_ = index.remove(id: second.id)
precondition(index.recording(id: first.id) != nil && index.recording(sessionId: id) == nil)
print("PASS Bounce full reconciliation keeps both local IDs but a single session lookup")
"""

with tempfile.TemporaryDirectory(prefix="plaud-recording-id-") as directory:
    tmp = Path(directory)
    main = tmp / "main.swift"
    main.write_text(harness.replace("MARK_SYNC", mark).replace("MERGE", merge))
    model_file = tmp / "RecordingFile.swift"
    model_file.write_text(model)
    runner = tmp / "check"
    subprocess.run(["swiftc", str(main), str(model_file), str(bounce), "-o", str(runner)], check=True)
    subprocess.run([str(runner)], check=True)
