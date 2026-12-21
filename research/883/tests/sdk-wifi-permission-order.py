#!/usr/bin/env python3
"""Compare how the iOS template and Bounce switch from BLE to Wi-Fi."""
from pathlib import Path
import subprocess
import sys
import tempfile

sdk, bounce = map(Path, sys.argv[1:])


def start_method(path):
    source = path.read_text()
    start = source.index("    func startWiFiTransfer() {")
    return source[start:source.index("\n    }", start) + len("\n    }")]


code = r"""
enum Location { case notDetermined, denied, restricted, authorizedWhenInUse }
final class CLLocationManager {
    static var authorization = Location.denied
    static var prompts = 0
    var authorizationStatus: Location { Self.authorization }
    var delegate: AnyObject?
    func requestWhenInUseAuthorization() { Self.prompts += 1 }
}
struct SyncProgress {
    let totalFiles: Int
    let syncedFiles: Int
    let currentFileName: String?
}
enum State {
    enum Phase { case openingHotspot }
    case wifiConnecting(Phase), wifiTransferring, syncing(SyncProgress), failed(String)
    var isWiFi: Bool {
        switch self { case .wifiConnecting, .wifiTransferring: return true; default: return false }
    }
}
final class Subject {
    var value = State.syncing(SyncProgress(totalFiles: 1, syncedFiles: 0, currentFileName: nil))
    func send(_ state: State) { value = state }
}
enum AppLog { static func log(_ text: String, level: String = "") {} }
enum AppCapabilities { static var wifiFastTransfer = true }
final class PlaudDeviceAgent {
    static let shared = PlaudDeviceAgent()
    var stops = 0
    var opens = 0
    func stopDownloadFile() { stops += 1 }
    func setDeviceWiFi(open: Bool) { if open { opens += 1 } }
}
final class PlaudWiFiAgent {
    static let shared = PlaudWiFiAgent()
    var delegate: AnyObject?
}
final class Template {
    static let locationDeniedMessage = "Location denied"
    let stateSubject = Subject()
    let locationManager = CLLocationManager()
    let locationObserver = CLLocationManager()
    var pendingDownloads = [1]
    var awaitingLocationForWiFi = false
    var currentExportSessionId: Int?
    var deviceTransferFinishedForCurrentExport = false
    var wifiRequestedDuringExport = false
    var totalToSync = 1
    var syncedCount = 0
    var expectingWiFiCallbacks = false
    var lastDisplayedSpeed = 0
    func armWiFiConnectWatchdog() {}
    TEMPLATE_METHOD
}
final class Bounce {
    let stateSubject = Subject()
    var state: State { stateSubject.value }
    let locationManager = CLLocationManager()
    var pendingDownloads = [1]
    var expectingWiFiCallbacks = false
    BOUNCE_METHOD
}
let radio = PlaudDeviceAgent.shared
let deniedTemplate = Template()
deniedTemplate.startWiFiTransfer()
precondition(radio.stops == 0 && radio.opens == 0 && deniedTemplate.pendingDownloads == [1])
let deniedBounce = Bounce()
deniedBounce.startWiFiTransfer()
precondition(radio.stops == 1 && radio.opens == 0 && deniedBounce.pendingDownloads.isEmpty)
print("PASS: denied location leaves the template's BLE transfer alone; Bounce stops BLE first")

CLLocationManager.authorization = .notDetermined
let promptTemplate = Template()
promptTemplate.startWiFiTransfer()
let promptBounce = Bounce()
promptBounce.startWiFiTransfer()
precondition(CLLocationManager.prompts == 2 && radio.stops == 2 && radio.opens == 0)
precondition(promptTemplate.awaitingLocationForWiFi && promptTemplate.pendingDownloads == [1])
precondition(promptBounce.pendingDownloads.isEmpty)
print("PASS: the initial prompt also preserves BLE only in the template")

AppCapabilities.wifiFastTransfer = false
let unavailable = Bounce()
unavailable.startWiFiTransfer()
precondition(radio.stops == 2 && unavailable.pendingDownloads == [1])
AppCapabilities.wifiFastTransfer = true
CLLocationManager.authorization = .authorizedWhenInUse
Template().startWiFiTransfer()
Bounce().startWiFiTransfer()
precondition(radio.stops == 4 && radio.opens == 2)
print("PASS: disabled Bounce build stops before touching BLE; authorization otherwise allows both to request Wi-Fi")
"""
code = code.replace("TEMPLATE_METHOD", start_method(sdk / "ios/PlaudTemplateApp/Managers/SyncManager.swift"))
code = code.replace("BOUNCE_METHOD", start_method(bounce / "app/Bounce/Device/SyncManager.swift"))
with tempfile.TemporaryDirectory(prefix="plaud-wifi-permission-") as work:
    program = Path(work) / "main.swift"
    program.write_text(code)
    subprocess.run(["swift", str(program)], check=True)
