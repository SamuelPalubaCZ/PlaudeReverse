#!/usr/bin/env python3
"""Exercise the published iOS template's Wi-Fi callbacks without a network or SDK."""
from pathlib import Path
import re
import subprocess
import sys
import tempfile


source = (Path(sys.argv[1]) / "ios/PlaudTemplateApp/Managers/SyncManager.swift").read_text()
names = ("wifiConnectResult", "wifiHandshake", "failWiFiConnect")
methods = []
for name in names:
    pattern = rf"^    (?:private )?func {name}\(.*?^    }}"
    match = re.search(pattern, source, re.M | re.S)
    if match is None:
        raise ValueError(f"Template method missing: {name}")
    methods.append(match[0])

harness = r'''
import Foundation

struct SyncProgress {
    let totalFiles: Int
    let syncedFiles: Int
    let currentFileName: String?
}
enum SyncState {
    case wifiConnecting, wifiTransferring(SyncProgress), failed(String)
    var label: String {
        switch self {
        case .wifiConnecting: return "connecting"
        case .wifiTransferring: return "transferring"
        case .failed: return "failed"
        }
    }
}
final class State {
    var value = SyncState.wifiConnecting
    func send(_ state: SyncState) { value = state }
}
enum AppLog {
    static func log(_ message: String, level: String = "") {}
}
final class PlaudDeviceAgent {
    static let shared = PlaudDeviceAgent()
    var hotspotChanges: [Bool] = []
    var ends = 0
    func setDeviceWiFi(open: Bool) { hotspotChanges.append(open) }
    func endWiFiTransfer() { ends += 1 }
}
final class PlaudWiFiAgent {
    static let shared = PlaudWiFiAgent()
    var listRequests = 0
    var disconnects = 0
    func getFileList(_ time: Int, _ index: Int, _ flag: Bool) { listRequests += 1 }
    func disconnect() { disconnects += 1 }
}
final class DeviceManager {
    static let shared = DeviceManager()
    var reconnects = 0
    func reconnectAfterWiFiTransfer() { reconnects += 1 }
}
final class Harness {
    let stateSubject = State()
    var expectingWiFiCallbacks = true
    var isWiFiConnecting = true
    var connectedWiFiSSID: String?
    var connectedWiFiPassword: String?
    var wifiTeardownWork: DispatchWorkItem?
    var watchdogCancels = 0
    func cancelWiFiConnectWatchdog() { watchdogCancels += 1 }
'''

scenarios = r'''
func flushMainQueue() {
    var drained = false
    DispatchQueue.main.async { drained = true }
    let deadline = Date().addingTimeInterval(2)
    while !drained && Date() < deadline {
        RunLoop.main.run(until: Date().addingTimeInterval(0.001))
    }
    precondition(drained, "Main queue did not drain")
}

let wifi = PlaudWiFiAgent.shared
let device = PlaudDeviceAgent.shared
let ordinary = Harness()
ordinary.wifiConnectResult(true, 0, "test")
flushMainQueue()
precondition(ordinary.stateSubject.value.label == "connecting" && wifi.listRequests == 0)
ordinary.wifiHandshake(0)
flushMainQueue()
precondition(ordinary.stateSubject.value.label == "transferring" && wifi.listRequests == 1)
ordinary.wifiConnectResult(false, 1, "late failure")
flushMainQueue()
precondition(ordinary.stateSubject.value.label == "transferring" && wifi.disconnects == 0)
print("PASS: join success alone requests no list; handshake requests one; later join failure is ignored")

let queued = Harness()
queued.wifiHandshake(0)
queued.wifiConnectResult(false, 1, "failure before queued state change")
flushMainQueue()
precondition(queued.stateSubject.value.label == "failed" && wifi.listRequests == 2)
precondition(wifi.disconnects == 1 && device.hotspotChanges == [false] && device.ends == 1)
print("OBSERVED: join failure before the queued state change closes the accepted session after requesting a list")

queued.wifiHandshake(0)
flushMainQueue()
precondition(!queued.expectingWiFiCallbacks)
precondition(queued.stateSubject.value.label == "transferring" && wifi.listRequests == 3)
print("OBSERVED: an injected success after teardown returns to transferring and requests a list")

ordinary.wifiHandshake(0)
flushMainQueue()
precondition(wifi.listRequests == 4)
print("OBSERVED: a repeated success requests the list again")
print("No real SDK, network, recorder or audio used. Callback delivery order is synthetic.")
'''

with tempfile.TemporaryDirectory() as temporary:
    runner = Path(temporary) / "WiFiCallbackOrder.swift"
    runner.write_text(harness + "\n" + "\n\n".join(methods) + "\n}\n" + scenarios)
    subprocess.run(["swift", str(runner)], check=True)
