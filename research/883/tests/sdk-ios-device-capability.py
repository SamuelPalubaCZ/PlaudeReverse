"""Replay how the iOS template and Bounce publish cached recorder capabilities."""
from pathlib import Path
import subprocess
import sys
import tempfile

sdk, bounce = map(Path, sys.argv[1:])
template = (sdk / "ios/PlaudTemplateApp/Managers/DeviceManager.swift").read_text()
bounce = (bounce / "app/Bounce/Device/DeviceManager.swift").read_text()

def methods(source, *markers):
    results = []
    for marker in markers:
        start = source.index(marker)
        end = source.index("\n    }", start) + len("\n    }")
        results.append(source[start:end])
    return "\n".join(results)

harness = r"""
import Foundation
struct BleDevice {
    let serialNumber: String
    let name: String
    let power = 80
    let isCharging = false
    let versionTypeStr = "V"
    let versionCode: Int
    let supportWiFi: Bool
}
struct PlaudDevice {
    let serialNumber: String
    let name: String
    let batteryLevel: Int
    let isCharging: Bool
    let storageUsed: Int
    let storageTotal: Int
    let firmwareVersion: String
    var latestFirmwareVersion: String?
    var latestFirmwareVersionCode: Int?
    let supportWiFi: Bool
}
final class Subject<Value> {
    var value: Value?
    func send(_ value: Value) { self.value = value }
}
enum ConnectionState { case connected }
struct FirmwareResult { let hasUpdate = false; let latestVersion = "" }
final class PlaudDeviceAgent {
    static let shared = PlaudDeviceAgent()
    var recentConnectDevice: BleDevice?
    var queried: [String] = []
    func getState() { queried.append("state") }
    func getStorage() { queried.append("storage") }
    func setDeviceWiFi(open: Bool) { preconditionFailure("Unexpected device operation") }
    func checkFirmwareUpdate(_ completion: (FirmwareResult) -> Void) { completion(FirmwareResult()) }
}
struct RecordingStore {
    static let shared = RecordingStore()
    func addPairedDevice(sn: String, name: String) {}
}
enum AppLog { static func log(_ message: String, level: String) {} }
enum DeviceLog { static func log(_ message: String) {} }
protocol Client {
    var published: PlaudDevice? { get }
    func bleBind(sn: String?, status: Int, protVersion: Int, timezone: Int)
    func refreshDeviceInfo()
}
final class Template: Client {
    let connectedDeviceSubject = Subject<PlaudDevice>()
    let connectionStateSubject = Subject<ConnectionState>()
    var published: PlaudDevice? { connectedDeviceSubject.value }
    var hasPopulatedDevice = false
    var awaitingHandshakeSN: String?
    var pendingDeviceWiFiClose = false
    let recoveryInProgress = false
    func fireRecoveryAttempt(_ success: Bool) {}
    func cloudBind(sn: String) {}
    func syncBeaconMonitoredDevices() {}
    func maybeStartBeaconWakeupSync() {}
    TEMPLATE
}
final class Bounce: Client {
    let deviceSubject = Subject<PlaudDevice>()
    var published: PlaudDevice? { deviceSubject.value }
    var hasPopulatedDevice = false
    BOUNCE
}
func drain() {
    var complete = false
    DispatchQueue.main.async { complete = true }
    while !complete { RunLoop.main.run(until: Date().addingTimeInterval(0.002)) }
}
let agent = PlaudDeviceAgent.shared
let target = BleDevice(serialNumber: "883-fixture", name: "Target", versionCode: 0x010106, supportWiFi: true)
let other = BleDevice(serialNumber: "other-fixture", name: "Other", versionCode: 0x010600, supportWiFi: false)
for (label, client) in [("iOS template", Template() as Client), ("Bounce", Bounce() as Client)] {
    agent.recentConnectDevice = nil
    client.bleBind(sn: target.serialNumber, status: 0, protVersion: 22, timezone: 0)
    drain()
    precondition(client.published?.serialNumber == target.serialNumber)
    precondition(client.published?.supportWiFi == false && client.published?.firmwareVersion == "")
    print("PASS \(label): no cached object yields false Wi-Fi support and empty firmware display")
    agent.recentConnectDevice = target
    agent.queried = []
    client.refreshDeviceInfo()
    precondition(agent.queried == ["state", "storage"] && client.published?.supportWiFi == false)
    client.bleBind(sn: target.serialNumber, status: 0, protVersion: 22, timezone: 0)
    drain()
    precondition(client.published?.supportWiFi == true && client.published?.firmwareVersion == "V1.1.6")
    print("PASS \(label): refresh requests state and storage; publishing the matching SDK object copies the Wi-Fi flag")
    agent.recentConnectDevice = other
    client.bleBind(sn: target.serialNumber, status: 0, protVersion: 22, timezone: 0)
    drain()
    precondition(client.published?.serialNumber == target.serialNumber)
    precondition(client.published?.name == "Other" && client.published?.firmwareVersion == "V1.6.0")
    precondition(client.published?.supportWiFi == false)
    print("PASS \(label): simulated out-of-order cache yields another recorder's name, firmware and Wi-Fi flag")
}
"""

template_code = methods(template, "    func bleBind(sn:", "    func refreshDeviceInfo() {",
                        "    private func formatFirmwareVersion(", "    private func formatVersionCode(")
bounce_code = methods(bounce, "    func bleBind(sn:", "    func refreshDeviceInfo() {",
                      "    private static func formatFirmwareVersion(")
with tempfile.TemporaryDirectory() as work:
    main = Path(work) / "main.swift"
    main.write_text(harness.replace("TEMPLATE", template_code).replace("BOUNCE", bounce_code))
    subprocess.run(["swift", str(main)], check=True, timeout=12)
