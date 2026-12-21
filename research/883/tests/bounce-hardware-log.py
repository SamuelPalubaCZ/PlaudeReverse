"""Exercise the pinned Bounce HardwareLogManager with mocked BLE callbacks."""
from pathlib import Path
import subprocess
import sys
import tempfile

root = Path(sys.argv[1])
relative_path = "app/Bounce/Device/HardwareLogManager.swift"
source = (root / relative_path).read_text()
manager = "\n".join(line for line in source.splitlines() if "import " not in line)

stubs = r'''
import Foundation
import Observation

@MainActor final class DeviceManager {
    static let shared = DeviceManager()
    let connectionState = ConnectionState()
    let device: Device? = nil
    struct ConnectionState { let isConnected = true }
    struct Device { let serialNumber = "mock-recorder" }
}

@MainActor final class BleAgent {
    static let shared = BleAgent()
    func getDeviceLogList(logType: Int) {}
    func startSyncDeviceLogFile(logType: Int) {}
    func stopSyncDeviceLogFile() {}
    func deleteDeviceLogFile(logType: Int) {}
}

enum DeviceLog { static func log(_ message: String) {} }
extension Data { var hexDescription: String { map { String(format: "%02x", $0) }.joined() } }
'''

cases = r'''
let manager = HardwareLogManager.shared
manager.fetchLogs()
switch CommandLine.arguments[1] {
case "list-only":
    manager.handleLogList(data: Data("LIST_ONLY".utf8))
    manager.stopSync()
    expectReady("LIST_ONLY", label: "list only, manual stop")
case "offsets":
    manager.handleSyncLogStart(data: Data())
    manager.handleLogData(start: 4, data: Data("BBBB".utf8), logType: 0)
    manager.handleLogData(start: 0, data: Data("AAAA".utf8), logType: 0)
    manager.handleSyncLogEnd(data: Data())
    expectReady("BBBBAAAA", label: "offsets 4 then 0, stream end")
case "late-tail":
    manager.handleLogData(start: 0, data: Data("BODY".utf8), logType: 0)
    manager.handleSyncLogStop()
    manager.handleSyncLogEnd(data: Data("TAIL".utf8))
    expectReady("BODY", label: "stop then nonempty end", excluding: "TAIL")
case "restart":
    try await Task.sleep(for: .milliseconds(100))
    manager.fetchLogs()
    try await Task.sleep(for: .milliseconds(100))
    guard case .failed(let reason) = manager.state,
          reason.contains("timed out") else {
        fatalError("Expected early timeout after restarting the fetch")
    }
    print("restart after 100 ms -> early timeout: " + reason)
default:
    fatalError("Unknown scenario")
}

@MainActor func expectReady(_ payload: String, label: String, excluding: String? = nil) {
    guard case .ready(let text, let url, _) = manager.state else {
        fatalError("Expected ready state")
    }
    defer { try? FileManager.default.removeItem(at: url) }
    precondition(text.hasSuffix(payload))
    if let excluding { precondition(!text.contains(excluding)) }
    print(label + " -> ready: " + payload)
}
'''

print(f"{relative_path} · pinned Bounce revision 2412335dfa0a8eae618d5d536e0f78621cdf6976", flush=True)
print("Actual manager code, BLE and device dependencies stubbed. No hardware traffic.", flush=True)
with tempfile.TemporaryDirectory() as folder:
    swift_file = Path(folder) / "main.swift"
    executable = Path(folder) / "hardware-log-test"
    swift_file.write_text(stubs + "\n" + manager + "\n" + cases)
    subprocess.run(["swiftc", "-swift-version", "6", str(swift_file), "-o", str(executable)], check=True)
    for scenario in ("list-only", "offsets", "late-tail", "restart"):
        subprocess.run([str(executable), scenario], check=True)
