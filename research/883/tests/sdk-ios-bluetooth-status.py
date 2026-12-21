#!/usr/bin/env python3
"""Compare the iOS template and Bounce state mappings without enabling any radio."""
from pathlib import Path
import subprocess
import sys
import tempfile

sdk, bounce = map(Path, sys.argv[1:])
template = (sdk / "ios/PlaudTemplateApp/Managers/DeviceManager.swift").read_text()
bounce_source = (bounce / "app/Bounce/Device/BluetoothStatus.swift").read_text()


def section(source, start, end):
    offset = source.index(start)
    return source[offset:source.index(end, offset)]


code = r"""
import Foundation

enum RadioState { case unknown, resetting, unsupported, unauthorized, poweredOff, poweredOn }
enum Authorization { case notDetermined, restricted, denied, allowedAlways }
final class CBCentralManager {
    static var authorization = Authorization.allowedAlways
    var state = RadioState.unknown
}
enum ConnectionState: Equatable { case disconnected, scanning, failed(String) }
struct Subject<T> {
    var value: T
    mutating func send(_ newValue: T) { value = newValue }
}
enum AppLog { static func log(_ message: String) {} }
final class PlaudDeviceAgent {
    static let shared = PlaudDeviceAgent()
    var scans = 0
    func startScan() { scans += 1 }
}
final class Template {
    var isBluetoothPowered = true
    var cachedBleDevices: [String] = []
    var scannedDevicesSubject = Subject<[String]>(value: [])
    var connectionStateSubject = Subject(value: ConnectionState.disconnected)
    static let bluetoothOffMessage = "off"
    SCAN
    POWER
    UPDATE
}
BOUNCE_ENUM
final class BounceMonitor {
    var central: CBCentralManager?
    BOUNCE_STATUS
}

let central = CBCentralManager()
let template = Template()
let bounce = BounceMonitor()
bounce.central = central

central.state = .unauthorized
CBCentralManager.authorization = .denied
template.centralManagerDidUpdateState(central)
template.startScan()
precondition(PlaudDeviceAgent.shared.scans == 1 && template.connectionStateSubject.value == .scanning)
precondition(bounce.status == .denied && !bounce.status.canScan)
print("PASS: cold template scan is attempted after unauthorized state; Bounce exposes denied")

central.state = .poweredOff
template.centralManagerDidUpdateState(central)
RunLoop.current.run(until: Date().addingTimeInterval(0.01))
template.startScan()
precondition(PlaudDeviceAgent.shared.scans == 1 && template.connectionStateSubject.value == .failed("off"))
CBCentralManager.authorization = .allowedAlways
precondition(bounce.status == .poweredOff)
central.state = .resetting
template.centralManagerDidUpdateState(central)
precondition(!template.isBluetoothPowered && bounce.status == .ready)
print("PASS: powered-off blocks scanning; transient resetting retains the template's previous power flag")

central.state = .poweredOn
template.centralManagerDidUpdateState(central)
precondition(template.isBluetoothPowered && bounce.status.canScan)
precondition(PlaudDeviceAgent.shared.scans == 1 && template.connectionStateSubject.value == .failed("off"))
template.startScan()
precondition(PlaudDeviceAgent.shared.scans == 2 && template.connectionStateSubject.value == .scanning)
print("PASS: observing powered-on does not restart the template's failed scan by itself")
"""
for marker, snippet in {
    "BOUNCE_ENUM": section(bounce_source, "enum BluetoothStatus:", "\n/// Bluetooth state,"),
    "BOUNCE_STATUS": section(bounce_source, "    var status: BluetoothStatus", "\n    /// Begin observing."),
    "SCAN": section(template, "    func startScan() {", "\n    func stopScan() {"),
    "POWER": section(template, "    func bleState(powered:", "\n    func bleScanOverTime()"),
    "UPDATE": section(template, "    func centralManagerDidUpdateState(", "\n}"),
}.items():
    code = code.replace(marker, snippet)

with tempfile.TemporaryDirectory(prefix="plaud-ios-bluetooth-status-") as work:
    program = Path(work) / "main.swift"
    program.write_text(code)
    subprocess.run(["swift", str(program)], check=True)
