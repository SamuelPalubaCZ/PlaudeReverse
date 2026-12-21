"""Run Bounce's Idle Sync state handling without Wi-Fi or a recorder."""
from pathlib import Path
import subprocess
import sys
import tempfile

root = Path(sys.argv[1])
relative_path = "app/Bounce/Device/IdleSyncManager.swift"
source = (root / relative_path).read_text().replace("import PlaudDeviceBasicSDK\n", "", 1)

harness = r'''
final class PlaudDeviceAgent {
    static let shared = PlaudDeviceAgent()
    var requestedConfigs: [UInt32] = []
    var requestedTests: [UInt32] = []
    var savedOperation: Int?
    var refreshCalls = 0

    func getWifiSyncEnable() { refreshCalls += 1 }
    func getWifiSyncList() { refreshCalls += 1 }
    func setWifiSyncEnable(value: Int) {}
    func setWifiSyncConfig(operation: Int, wifiIndex: UInt32, ssid: String, password: String) {
        savedOperation = operation
    }
    func deleteWifiSyncConfig(wifiIndices: [UInt32]) {}
    func setWifiSyncTest(wifiIndex: UInt32) { requestedTests.append(wifiIndex) }
    func getWifiSyncConfig(wifiIndex: UInt32) { requestedConfigs.append(wifiIndex) }
}

enum DeviceLog {
    static func log(_ message: String) {}
}

let manager = IdleSyncManager.shared
let device = PlaudDeviceAgent.shared
var networks: [IdleSyncManager.Network] = []
var results: [UInt32: IdleSyncManager.TestResult] = [:]
let networkObservation = manager.networksPublisher.sink { networks = $0 }
let resultObservation = manager.testResultsPublisher.sink { results = $0 }
defer {
    networkObservation.cancel()
    resultObservation.cancel()
}

manager.refresh()
precondition(device.refreshCalls == 2)
manager.handleListReceived([1, 0, 3])
precondition(device.requestedConfigs == [1, 0, 3])
precondition(networks.allSatisfy { $0.ssid.isEmpty })
precondition(manager.nextFreeIndex() == 2)
manager.handleConfigReceived(index: 1, ssid: "synthetic-network")
precondition(networks.first?.ssid == "synthetic-network")
print("stored indices -> individual SSID queries; first free index 2")

manager.saveNetwork(index: 2, ssid: "synthetic", password: "")
precondition(device.savedOperation == 0)
print("save command -> operation 0 in pinned Bounce")

manager.test(index: 0)
precondition(results[0] == .testing && device.requestedTests == [0])
manager.handleTestResult(index: 0, result: 4)
precondition(results[0]?.label == "Couldn't connect (code 4)")
print("synthetic transfer-failed result -> generic connection message")

manager.handleTestResult(index: 0, result: 0)
manager.handleListReceived([1, 3])
precondition(!networks.contains(where: { $0.index == 0 }) && results[0] == .succeeded)
manager.handleListReceived([1, 3, 0])
manager.handleConfigReceived(index: 0, ssid: "replacement")
precondition(results[0] == .succeeded)
print("remove and reuse index -> previous success remains attached to the index")

manager.handleUrl("https://example.invalid/test-fixture")
precondition(results[0] == .succeeded && device.requestedTests == [0])
print("reported URL -> diagnostic logging only in the inspected handler")
'''

print(f"{relative_path} · pinned Bounce revision 2412335dfa0a8eae618d5d536e0f78621cdf6976", flush=True)
print("Actual manager code with simulated SDK notifications; no Wi-Fi or recorder traffic.", flush=True)
with tempfile.TemporaryDirectory() as folder:
    swift_file = Path(folder) / "main.swift"
    swift_file.write_text(source + "\n" + harness)
    subprocess.run(["swift", str(swift_file)], check=True)
