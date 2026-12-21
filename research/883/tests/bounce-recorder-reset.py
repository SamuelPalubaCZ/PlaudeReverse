#!/usr/bin/env python3
"""Check Bounce's reset and erase wrappers using in-process spies only."""
from pathlib import Path
import re
import subprocess
import sys
import tempfile

root = Path(sys.argv[1]) / "app/Bounce/Device"
source = (root / "DeviceManager.swift").read_text()
methods = [
    re.search(rf"^    func {name}\(.*?^    }}", source, re.M | re.S)[0]
    for name in ("clearAllFiles", "restoreFactory", "unpair")
]
models = (root / "Models/DeviceModels.swift").read_text()
sync_state = re.search(
    r"^enum SyncState: Equatable \{.*?^    }(?=\n\n    var progress)",
    models,
    re.M | re.S,
)[0] + "\n}"

stubs = r'''
import Foundation

struct SyncProgress: Equatable {}
struct WiFiConnectPhase: Equatable {}
enum ConnectionState { case disconnected }
struct Device { let serialNumber: String }
struct Signal<Value> { func send(_ value: Value) {} }

final class RecorderAgent {
    static let shared = RecorderAgent()
    var requests: [String] = []
    func clearAllFiles() { requests.append("erase") }
    func restoreFactory() { requests.append("factory reset") }
    func depair(clear: Bool) { requests.append("depair clear=\(clear)") }
}
typealias PlaudDeviceAgent = RecorderAgent

final class SyncManager {
    static let shared = SyncManager()
    var state = SyncState.idle
    var resetCount = 0
    func reset() { resetCount += 1 }
}

final class RecordingStore {
    static let shared = RecordingStore()
    var removed: [String] = []
    func removePairedDevice(sn: String) { removed.append(sn) }
}

struct DeviceLog { static func log(_ message: String) {} }

final class Harness {
    var isUserDisconnect = false
    var hasPopulatedDevice = true
    let device: Device? = Device(serialNumber: "fictional-recorder")
    let deviceSubject = Signal<Device?>()
    let connectionStateSubject = Signal<ConnectionState>()
    var storageChecks: [Bool] = []
    var stopCount = 0

    func refreshStorage(settling: Bool) { storageChecks.append(settling) }
    func stopAutoReconnect() { stopCount += 1 }
'''

cases = r'''
let manager = Harness()
let agent = RecorderAgent.shared
for state in [SyncState.syncing(SyncProgress()), .wifiConnecting(WiFiConnectPhase()),
              .wifiTransferring(SyncProgress())] {
    SyncManager.shared.state = state
    precondition(!manager.clearAllFiles())
    precondition(!manager.restoreFactory())
}
precondition(agent.requests.isEmpty && manager.storageChecks.isEmpty)
precondition(RecordingStore.shared.removed.isEmpty)
print("PASS: active BLE sync, Wi-Fi setup and Wi-Fi transfer block both requests")

SyncManager.shared.state = .idle
precondition(manager.clearAllFiles())
precondition(agent.requests == ["erase"])
precondition(manager.storageChecks == [true] && RecordingStore.shared.removed.isEmpty)
print("PASS: erase returns after requesting a storage refresh without a reply")

precondition(manager.restoreFactory())
precondition(agent.requests == ["erase", "factory reset", "depair clear=true"])
precondition(RecordingStore.shared.removed == ["fictional-recorder"])
precondition(SyncManager.shared.resetCount == 1 && manager.stopCount == 1)
print("PASS: factory reset sends depair(clear: true) and removes the local pairing without a reply")
print("No real SDK, BLE connection, recorder, files or account affected.")
'''

with tempfile.TemporaryDirectory() as work:
    swift = Path(work) / "VerifyBounceReset.swift"
    swift.write_text(stubs + "\n".join(methods) + "\n}\n" + sync_state + "\n" + cases)
    subprocess.run(["swift", str(swift)], check=True)
