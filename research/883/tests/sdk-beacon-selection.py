"""Run firmware formatting and monitored-device selection from the iOS SDK sample."""
from pathlib import Path
import re
import subprocess
import sys
import tempfile

root = Path(sys.argv[1]) / "ios/PlaudTemplateApp"
manager = (root / "Managers/DeviceManager.swift").read_text()
panel = (root / "UI/Home/DevicePanelViewController.swift").read_text()

def extract_member(source, first_line):
    start = source.index(first_line)
    end = source.index("\n    }", start) + len("\n    }")
    return source[start:end]

limit = re.search(r"^    static let maxBeaconMonitoredDevices = \d+$", manager, re.M)[0]
selection = extract_member(manager, "    private func syncBeaconMonitoredDevices()")
version_gate = extract_member(panel, "    private var firmwareMaySupportBeacon: Bool")

harness = '''
import Foundation

final class RecordingStore {
    static let shared = RecordingStore()
    var pairedDeviceSNs: [String] = []
    var activeDeviceSN: String?
}
final class PlaudDeviceAgent {
    static let shared = PlaudDeviceAgent()
    var monitored: [String] = []
    func updateBeaconMonitoredDevices(serialNumbers: [String]) {
        monitored = serialNumbers
    }
}
enum AppLog {
    static func log(_ message: String, level: String) {}
}
struct Harness {
    struct Device { let firmwareVersion: String }
    var device: Device
''' + limit + "\n" + selection + "\n" + version_gate + '''
    func checkVersion(_ expected: Bool) {
        precondition(firmwareMaySupportBeacon == expected)
        print(device.firmwareVersion + " -> waiting placeholder eligible: " + String(expected))
    }

    func checkSelection(active: String?, expected: [String]) {
        RecordingStore.shared.activeDeviceSN = active
        syncBeaconMonitoredDevices()
        precondition(PlaudDeviceAgent.shared.monitored == expected)
        print("active " + (active ?? "none") + " -> " + expected.joined(separator: ", "))
    }
}

for (version, eligible) in [
    ("V1.1.6", false), ("1.6.0", false), ("V1.7", false),
    ("V1.7.0", true), ("T1.7.0", true), ("V1.10.0", true)
] {
    Harness(device: .init(firmwareVersion: version)).checkVersion(eligible)
}
let harness = Harness(device: .init(firmwareVersion: "V1.7.0"))
RecordingStore.shared.pairedDeviceSNs = ["A", "B", "C", "D", "E", "F"]
harness.checkSelection(active: "A", expected: ["A", "F", "E", "D"])
harness.checkSelection(active: nil, expected: ["F", "E", "D", "C"])
RecordingStore.shared.pairedDeviceSNs = []
harness.checkSelection(active: nil, expected: [])
'''

print("Plaud iOS sample bdd0f1fe74547b8bb5ea1ff88e8ea3faab06a405", flush=True)
print("Actual version predicate and device selection; no UIKit, Core Location or BLE.", flush=True)
with tempfile.TemporaryDirectory() as folder:
    swift_file = Path(folder) / "main.swift"
    swift_file.write_text(harness)
    subprocess.run(["swift", str(swift_file)], check=True)
