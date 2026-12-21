#!/usr/bin/env python3
"""Check published iOS transfer readouts with simulated SDK callbacks."""
from pathlib import Path
import re
import subprocess
import sys
import tempfile

bounce_root, sdk_root = (Path(arg) for arg in sys.argv[1:])
bounce = bounce_root / "app/Bounce/Device"
sdk = sdk_root / "ios/PlaudTemplateApp"


def member(source, pattern):
    return re.search(rf"^{pattern}.*?^    }}", source.read_text(), re.M | re.S)[0]


bounce_handler = member(bounce / "SyncManager.swift", r"    func handleDownloadProgress\(")
sdk_handler = member(sdk / "Managers/SyncManager.swift", r"    func handleDownloadProgress\(")
bounce_progress = re.search(
    r"^struct SyncProgress: Equatable \{.*?^}", (bounce / "Models/DeviceModels.swift").read_text(),
    re.M | re.S,
)[0].replace("struct SyncProgress:", "struct BounceProgress:")
sdk_progress = (sdk / "Models/SyncProgress.swift").read_text()

stubs = """
import Foundation

struct Recording {
    var sessionId: Int
    var name: String
    var displayTitle: String { name }
}
final class RecordingStore {
    static let shared = RecordingStore()
    let allFiles = [Recording(sessionId: 7, name: "Synthetic")]
    func recording(sessionId: Int) -> Recording? { allFiles.first { $0.sessionId == sessionId } }
}
final class PlaudDeviceAgent {
    static let shared = PlaudDeviceAgent()
    var currentDownloadSpeedKBps = 0.0
}
final class StateLog<Progress> {
    enum Value {
        case syncing(Progress)
    }
    var samples: [Progress] = []
    func send(_ value: Value) {
        switch value { case .syncing(let progress): samples.append(progress) }
    }
}

final class Template {
    let stateSubject = StateLog<SyncProgress>()
    var totalToSync = 1
    var syncedCount = 0
    var lastDisplayedSpeed = 0.0
}
final class Bounce {
    let stateSubject = StateLog<BounceProgress>()
    var totalToSync = 1
    var syncedCount = 0
    var currentFileSize = 1_000_000
    var lastProgressAt: Date?
    var lastProgressBytes = 0.0
}
"""

cases = """
let template = Template()
let agent = PlaudDeviceAgent.shared
agent.currentDownloadSpeedKBps = 2.5
template.handleDownloadProgress(sessionId: 7, progress: 35, message: "")
agent.currentDownloadSpeedKBps = 0
template.handleDownloadProgress(sessionId: 7, progress: 99, message: "")
template.handleDownloadProgress(sessionId: 7, progress: 100, message: "")
await withCheckedContinuation { continuation in
    DispatchQueue.main.async { continuation.resume() }
}
let templateSamples = template.stateSubject.samples
precondition(templateSamples.count == 3)
precondition(templateSamples[0].bytesPerSecond == 2560 && !templateSamples[0].isConverting)
precondition(templateSamples[1].bytesPerSecond == 2560 && !templateSamples[1].isConverting)
precondition(templateSamples[2].bytesPerSecond == 0 && templateSamples[2].isConverting)
precondition(templateSamples[1].progressFraction < templateSamples[2].progressFraction)
print("PASS: official template uses SDK speed, keeps the last positive value at zero, and suppresses speed while converting")
print("OBSERVED: the modeled bar fraction still advances from 99% to 100% in the conversion phase")

let bounce = Bounce()
bounce.lastProgressAt = Date(timeIntervalSinceNow: -1)
bounce.lastProgressBytes = 990_000
bounce.handleDownloadProgress(sessionId: 7, progress: 100)
let bounceLast = bounce.stateSubject.samples.last!
precondition(bounceLast.fraction == 1 && bounceLast.bytesPerSecond > 0)
print("OBSERVED: Bounce reports both 100% and a positive estimated transfer speed on the same callback")

let firstOfTwo = SyncProgress(totalFiles: 2, syncedFiles: 1, currentFileName: nil)
precondition(firstOfTwo.progressFraction == 0.5)
print("PASS: finishing one item out of two is 50% independently of the files' sizes")
print("Simulated SDK callbacks; no Wi-Fi, BLE, physical recorder or real recording was used.")
"""

with tempfile.TemporaryDirectory() as work:
    path = Path(work) / "VerifyTransferProgress.swift"
    path.write_text(
        sdk_progress + "\n" + bounce_progress + "\n" + stubs
        + "\nextension Template {\n" + sdk_handler + "\n}\n"
        + "\nextension Bounce {\n" + bounce_handler.replace("SyncProgress(", "BounceProgress(") + "\n}\n"
        + cases,
        encoding="utf-8",
    )
    subprocess.run(["swift", str(path)], check=True)
