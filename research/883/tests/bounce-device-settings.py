#!/usr/bin/env python3
"""Exercise Bounce's DeviceSettings with no radio or real Plaud SDK."""
import subprocess
import sys
import tempfile
from pathlib import Path

source = Path(sys.argv[1]) / "app/Bounce/Device/DeviceSettings.swift"
settings = source.read_text(encoding="utf-8")
for original, replacement in {
    "import Foundation": "import Foundation\nimport Observation",
    "import PlaudBleSDK\nimport PlaudDeviceBasicSDK\n": "",
    "private let defaults = UserDefaults.standard": "private let defaults = testDefaults",
}.items():
    assert settings.count(original) == 1, original
    settings = settings.replace(original, replacement)

stubs = """
let suite = "PlaudDeviceSettingsTest." + UUID().uuidString
let testDefaults = UserDefaults(suiteName: suite)!
defer { testDefaults.removePersistentDomain(forName: suite) }

enum RecScene: Int { case sample }
enum RecMode: Int { case sample }
enum VadSensitivity: Int { case sample }
enum VpuGain: Int { case sample }

final class PlaudDeviceAgent {
    static let shared = PlaudDeviceAgent()
    var calls: [String] = []
    func readMicGain() { calls.append("readMicGain") }
    func setMicGain(value: Int) { calls.append("setMicGain:\\(value)") }
}

final class BleAgent {
    static let shared = BleAgent()
    var calls: [String] = []
    func setRecScene(type: RecScene) { calls.append("scene:\\(type.rawValue)") }
    func setRecMode(type: RecMode) { calls.append("mode:\\(type.rawValue)") }
    func openVAD(open: Bool) { calls.append("VAD:\\(open)") }
    func setVadSensitivity(sensitivity: VadSensitivity) { calls.append("sensitivity:\\(sensitivity.rawValue)") }
    func setVpuGain(gain: VpuGain) { calls.append("VPU:\\(gain.rawValue)") }
    func setLedState(onOff: Int) { calls.append("LED:\\(onOff)") }
    func setAutoPowerOff(value: Int) { calls.append("power:\\(value)") }
}
"""
checks = """
let deviceSettings = DeviceSettings.shared
let first = "test-a"
let second = "test-b"
precondition(deviceSettings.micGain == nil)
deviceSettings.setMicGain(14)
deviceSettings.refreshMicGain()
precondition(PlaudDeviceAgent.shared.calls == ["setMicGain:14", "readMicGain"])
precondition(deviceSettings.micGain == nil)
print("PASS: microphone set/read requests leave Unknown until a callback")
deviceSettings.handleMicGain(0)
precondition(deviceSettings.micGain == 0)
deviceSettings.refreshMicGain()
precondition(deviceSettings.micGain == 0)
deviceSettings.handleMicGain(14)
precondition(deviceSettings.micGain == 14)
print("PASS: the simulated callback accepts raw 0; refresh retains the previous value until a new reply")

precondition(deviceSettings.scene(for: first) == nil)
precondition(deviceSettings.mode(for: first) == nil)
precondition(deviceSettings.vadEnabled(for: first) == nil)
precondition(deviceSettings.vadSensitivity(for: first) == nil)
precondition(deviceSettings.vpuGain(for: first) == nil)
precondition(deviceSettings.ledEnabled(for: first) == nil)
precondition(deviceSettings.autoPowerOff(for: first) == nil)

deviceSettings.setScene(.sample, for: first)
deviceSettings.setMode(.sample, for: first)
deviceSettings.setVadEnabled(false, for: first)
deviceSettings.setVadSensitivity(.sample, for: first)
deviceSettings.setVpuGain(.sample, for: first)
deviceSettings.setLedEnabled(false, for: first)
deviceSettings.setAutoPowerOff(.never, for: first)
precondition(BleAgent.shared.calls == ["scene:0", "mode:0", "VAD:false",
    "sensitivity:0", "VPU:0", "LED:0", "power:0"])
precondition(deviceSettings.scene(for: first) == .sample)
precondition(deviceSettings.mode(for: first) == .sample)
precondition(deviceSettings.vadEnabled(for: first) == false)
precondition(deviceSettings.vadSensitivity(for: first) == .sample)
precondition(deviceSettings.vpuGain(for: first) == .sample)
precondition(deviceSettings.ledEnabled(for: first) == false)
precondition(deviceSettings.autoPowerOff(for: first) == .never)
precondition(deviceSettings.scene(for: second) == nil)
precondition(deviceSettings.mode(for: second) == nil)
precondition(deviceSettings.vadEnabled(for: second) == nil)
precondition(deviceSettings.vadSensitivity(for: second) == nil)
precondition(deviceSettings.vpuGain(for: second) == nil)
precondition(deviceSettings.ledEnabled(for: second) == nil)
precondition(deviceSettings.autoPowerOff(for: second) == nil)
print("PASS: all seven requested preferences appear under one serial without SDK replies")
deviceSettings.setLedEnabled(true, for: first)
for option in DeviceSettings.AutoPowerOffOption.allCases {
    deviceSettings.setAutoPowerOff(option, for: first)
}
precondition(Array(BleAgent.shared.calls.suffix(6)) ==
    ["LED:1", "power:0", "power:5", "power:10", "power:15", "power:30"])
print("PASS: Bounce sends 1 for LED on and the literal values 0/5/10/15/30 for power-off")
print("No BLE connection; no firmware capabilities or accepted values inferred.")
"""

with tempfile.TemporaryDirectory() as temporary:
    script = Path(temporary) / "VerifyDeviceSettings.swift"
    script.write_text(settings + stubs + checks, encoding="utf-8")
    subprocess.run(["swift", str(script)], check=True)
