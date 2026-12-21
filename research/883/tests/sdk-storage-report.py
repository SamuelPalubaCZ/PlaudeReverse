#!/usr/bin/env python3
"""Exercise the public iOS template's storage and recording callback handling."""
import argparse
from pathlib import Path
import tempfile
import subprocess

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("sdk", type=Path)
args = parser.parse_args()
app = args.sdk / "ios/PlaudTemplateApp"
manager = (app / "Managers/DeviceManager.swift").read_text()
home = (app / "UI/Home/HomeViewController.swift").read_text()
recording = (app / "Managers/RecordingManager.swift").read_text()


def method(source, name):
    start = source.index(f"    func {name}(")
    end = source.index("\n    }", start) + len("\n    }")
    return source[start:end]


callbacks = "\n".join(method(manager, name) for name in ("bleStorage", "bleRecordStart", "bleRecordStop"))
handlers = "\n".join(method(recording, name) for name in ("handleRecordStart", "handleRecordStop"))
format_lines = "\n".join(
    line for line in home.splitlines()
    if any(field in line for field in ("let usedGB = ", "let totalGB = ", "storageValueLabel.text = "))
)
assert len(format_lines.splitlines()) == 3

harness = r"""
import Foundation

struct Device {
    var storageTotal: Int64 = 0
    var storageUsed: Int64 = 0
}

struct Subject<T> {
    var value: T
    mutating func send(_ newValue: T) { value = newValue }
}

enum RecordingState: Equatable {
    case idle
    case recording(sessionId: Int, startedAt: Date)
}

final class RecordingManager {
    static let shared = RecordingManager()
    var stateSubject = Subject<RecordingState>(value: .idle)
    var stoppedTimerCount = 0
    func startWaveformTimer() {}
    func stopWaveformTimer() { stoppedTimerCount += 1 }
    RECORD_HANDLERS
}

final class SyncManager {
    static let shared = SyncManager()
    var syncRequestCount = 0
    func startSync() { syncRequestCount += 1 }
}

enum AppLog {
    static func log(_ message: String) {}
}

final class PlaudDeviceAgent {
    static let shared = PlaudDeviceAgent()
    var syncedSessions: [Int] = []
    func syncFile(sessionId: Int, start: Int, end: Int) { syncedSessions.append(sessionId) }
}

final class DeviceManager {
    var connectedDeviceSubject = Subject<Device?>(value: Device())
    CALLBACKS
}

func storageLabel(_ device: Device) -> String {
    var storageValueLabel = (text: "", unused: false)
    FORMAT_STORAGE
    return storageValueLabel.text
}

let manager = DeviceManager()
precondition(storageLabel(manager.connectedDeviceSubject.value!) == "0.0 GB / 0.0 GB")
print("PASS Before the first storage reply the initialized model renders 0.0 GB / 0.0 GB")

manager.bleStorage(total: 64_000_000_000, free: 48_000_000_000, duration: 600_000)
manager.bleRecordStart(sessionId: 99, start: 0, status: 1, scene: 0, startTime: 99, reason: 0)
DispatchQueue.main.async {
    let device = manager.connectedDeviceSubject.value!
    precondition(device.storageTotal == 64_000_000_000 && device.storageUsed == 16_000_000_000)
    precondition(storageLabel(device) == "14.9 GB / 59.6 GB")
    precondition(RecordingManager.shared.stateSubject.value == .recording(
        sessionId: 99, startedAt: Date(timeIntervalSince1970: 99)))
    precondition(PlaudDeviceAgent.shared.syncedSessions.isEmpty)
    print("PASS 64 decimal GB renders as 59.6 GB because the template divides by 2^30")
    print("PASS A simulated full-storage start reaches the recording state, without opening a stream")

    manager.bleStorage(total: 64_000_000_000, free: 48_000_000_000, duration: 1_200_000)
    DispatchQueue.main.async {
        precondition(storageLabel(manager.connectedDeviceSubject.value!) == storageLabel(device))
        print("PASS Changing only the estimated recording duration does not affect the stock display")

        manager.bleRecordStop(sessionId: 98, reason: 0, fileExist: false, fileSize: 0)
        DispatchQueue.main.async {
            precondition(RecordingManager.shared.stateSubject.value == .idle)
            precondition(RecordingManager.shared.stoppedTimerCount == 1)
            print("OBSERVED A stop for a different session with no file clears the current session state")
            manager.bleRecordStop(sessionId: 98, reason: 0, fileExist: false, fileSize: 0)
        }
        DispatchQueue.main.asyncAfter(deadline: .now() + 1.5) {
            precondition(RecordingManager.shared.stoppedTimerCount == 2)
            precondition(SyncManager.shared.syncRequestCount == 2)
            print("OBSERVED Two stop callbacks without a saved file each schedule a later sync call")
            exit(0)
        }
    }
}
dispatchMain()
"""

with tempfile.TemporaryDirectory(prefix="plaud-sdk-storage-") as directory:
    tmp = Path(directory)
    main = tmp / "main.swift"
    main.write_text(harness.replace("RECORD_HANDLERS", handlers).replace("CALLBACKS", callbacks)
                    .replace("FORMAT_STORAGE", format_lines))
    runner = tmp / "check"
    subprocess.run(["swiftc", str(main), "-o", str(runner)], check=True)
    subprocess.run([str(runner)], check=True, timeout=10)
