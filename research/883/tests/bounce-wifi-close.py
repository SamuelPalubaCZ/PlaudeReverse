#!/usr/bin/env python3
"""Check Bounce's transfer completion state with no recorder SDK."""
from pathlib import Path
import re
import subprocess
import sys
import tempfile

source = (Path(sys.argv[1]) / "app/Bounce/Device/SyncManager.swift").read_text()
names = ("handleWiFiClose", "wifiDownloadNext", "handleWiFiExportFailure")
methods = [
    re.search(rf"^    (?:fileprivate |private )?func {name}\(.*?^    }}", source, re.M | re.S)[0]
    for name in names
]
stubs = r'''
import Foundation

struct SyncProgress {
    let totalFiles: Int
    let syncedFiles: Int
    let currentFileName: String?
}
enum SyncState {
    case idle, wifiConnecting, completed
    case wifiTransferring(SyncProgress)
    var isWiFi: Bool {
        switch self {
        case .wifiConnecting, .wifiTransferring: return true
        default: return false
        }
    }
}
final class State {
    var value = SyncState.idle
    func send(_ state: SyncState) { value = state }
}

final class RecordingStore {
    static let shared = RecordingStore()
    let audioDirectory = URL(fileURLWithPath: "/unused")
    func recording(sessionId: Int) -> Record? { nil }
    struct Record { let displayTitle: String }
}
struct WiFiExportHandler { let sessionId: Int; let owner: Harness }

final class PlaudDeviceAgent {
    static let shared = PlaudDeviceAgent()
    var endCalls = 0
    func endWiFiTransfer() { endCalls += 1 }
}

final class PlaudWiFiAgent {
    static let shared = PlaudWiFiAgent()
    var attempts: [Int] = []
    func exportAudioViaWiFi(sessionId: Int, outputDir: String, format: Int,
                           channels: Int, callback: WiFiExportHandler) {
        attempts.append(sessionId)
    }
}

final class Harness {
    static let exportFormat = 0
    struct RemoteFile { let sessionId: Int }
    let stateSubject = State()
    var state: SyncState { stateSubject.value }
    var expectingWiFiCallbacks = true
    var isWiFiConnecting = false
    var wifiPending: [RemoteFile] = []
    var wifiTotalToSync = 0
    var wifiSyncedCount = 0
    var wifiExportHandler: WiFiExportHandler?
    var teardownCount = 0

    func tearDownWiFi() { teardownCount += 1 }
    func begin() { wifiDownloadNext() }
'''

cases = r'''
let manager = Harness()
manager.wifiTotalToSync = 2
manager.wifiPending = [.init(sessionId: 101), .init(sessionId: 102)]
manager.begin()
manager.handleWiFiExportFailure(sessionId: 101)
guard case .wifiTransferring(let progress) = manager.state else {
    preconditionFailure("Second file did not start")
}
precondition(progress.syncedFiles == 1)
manager.handleWiFiExportFailure(sessionId: 102)
guard case .completed = manager.state else {
    preconditionFailure("Queue did not close")
}
precondition(manager.wifiSyncedCount == 2 && manager.teardownCount == 1)
precondition(PlaudWiFiAgent.shared.attempts == [101, 102])
print("OBSERVED: two failed exports count as two processed files and the queue reports completed")

let interrupted = Harness()
interrupted.wifiTotalToSync = 2
interrupted.wifiPending = [.init(sessionId: 201), .init(sessionId: 202)]
interrupted.begin()
interrupted.handleWiFiClose()
guard case .completed = interrupted.state else {
    preconditionFailure("Unexpected close result")
}
precondition(interrupted.wifiSyncedCount == 0 && interrupted.wifiPending.count == 1)
precondition(!interrupted.expectingWiFiCallbacks && PlaudDeviceAgent.shared.endCalls == 1)
print("OBSERVED: Wi-Fi close during transfer reports completed even with zero exported files and one still queued")
print("No real SDK, Wi-Fi, BLE, recordings or device used.")
'''
with tempfile.TemporaryDirectory() as work:
    script = Path(work) / "VerifyBounceWiFiClose.swift"
    script.write_text(stubs + "\n".join(methods) + "\n}\n" + cases, encoding="utf-8")
    subprocess.run(["swift", str(script)], check=True)
