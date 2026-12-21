#!/usr/bin/env python3
"""Exercise Bounce's upstream recording callbacks with synthetic SDK events on macOS."""
import argparse
from pathlib import Path
import subprocess
import tempfile

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("bounce", type=Path)
app = parser.parse_args().bounce / "app/Bounce/Device"
source = (app / "DeviceManager.swift").read_text()
callbacks = []
for name in ("blePenState", "bleRecordStart", "bleRecordStop", "bleRecordPause", "bleRecordResume"):
    start = source.index(f"    func {name}(")
    end = source.index("\n    }", start)
    callbacks.append(source[start:end + len("\n    }")])

harness = r"""
import Foundation

enum RecordingState: Equatable {
    case idle
    case recording(sessionId: Int, startedAt: Date)
    case paused(sessionId: Int)

    var id: Int? {
        switch self {
        case .idle: return nil
        case .recording(let id, _), .paused(let id): return id
        }
    }
}

final class BleAgent {
    static let shared = BleAgent()
    var isRecording = false
    var sessionId = 0
}

final class DeviceManager {
    static let shared = DeviceManager()
    var streamStarts: [Int] = []
    func startLivePCMStream(sessionId: Int, start: Int) { streamStarts.append(sessionId) }
    func populateDeviceFromCache() {}
    func refreshStorage() {}

    CALLBACKS
}

enum DeviceLog { static func log(_ text: String) {} }
enum TranscribeLog { static func log(_ text: String) {} }
final class PlaceStore {
    static let shared = PlaceStore()
    func captureAtRecordStart(sessionId: Int) {}
}
final class DeliverySettings {
    static let shared = DeliverySettings()
    let liveTranscription = false
    let transcriptionLocale = Locale(identifier: "cs")
}
final class LiveTranscriber {
    static let shared = LiveTranscriber()
    func start(sessionId: Int, locale: Locale) {}
    func stop() async -> String? { nil }
    func suspendStreaming() {}
    func resumeStreaming() {}
    func ingest(_ data: Data) {}
}
final class LiveTranscriptStore {
    static let shared = LiveTranscriptStore()
    func hold(_ transcript: String, forSessionId: Int) {}
}
final class SyncManager {
    static let shared = SyncManager()
    func startSync() {}
}
final class JXRecordVolumer {
    static let shared = JXRecordVolumer()
    func averageVolume(_ data: Data) -> Float { 0 }
}

@main
struct Runner {
    static func main() {
        let device = DeviceManager.shared
        let recorder = RecordingManager.shared
        let old = 101
        let current = 102
        func flush() {
            var processed = false
            DispatchQueue.main.async { processed = true }
            let deadline = Date().addingTimeInterval(2)
            while !processed && Date() < deadline {
                RunLoop.main.run(until: Date().addingTimeInterval(0.01))
            }
            precondition(processed)
        }
        func reportActive(_ id: Int) {
            BleAgent.shared.sessionId = id
            device.blePenState(state: 0x1003, privacy: 0, keyState: 0, uDisk: 0,
                               findMyToken: 0, hasSndpKey: 0, deviceAccessToken: 0)
            flush()
        }

        reportActive(old)
        precondition(recorder.state.id == old && device.streamStarts == [old])
        print("PASS Active report while idle adopts the existing session")

        reportActive(old)
        precondition(recorder.state.id == old && device.streamStarts == [old])
        print("PASS Repeated active report for the same running session does not reopen the stream")

        reportActive(current)
        precondition(recorder.state.id == old && device.streamStarts == [old])
        print("OBSERVED Active report with a different id does not replace stale running state")

        device.bleRecordStart(sessionId: current, start: 0, status: 0, scene: 0, startTime: 0, reason: 0)
        flush()
        precondition(recorder.state.id == current)
        device.bleRecordStop(sessionId: old, reason: 3, fileExist: true, fileSize: 4000)
        flush()
        precondition(recorder.state == .idle)
        print("OBSERVED A late stop for an older session clears the newer running state")

        device.bleRecordStart(sessionId: current, start: 0, status: 1, scene: 0, startTime: 0, reason: 0)
        flush()
        precondition(recorder.state.id == current && device.streamStarts == [old, current])
        print("OBSERVED A rejected start changes local state but does not open a stream")

        device.bleRecordPause(sessionId: current, reason: 0, fileExist: true, fileSize: 4000)
        flush()
        precondition(recorder.state == .paused(sessionId: current))
        device.bleRecordResume(sessionId: current, start: 4000, status: 3, scene: 0, startTime: 0)
        flush()
        precondition(recorder.state.id == current && recorder.state != .paused(sessionId: current))
        print("OBSERVED A rejected resume replaces paused state with running")
    }
}
"""

with tempfile.TemporaryDirectory(prefix="bounce-recording-state-") as dirname:
    tmp = Path(dirname)
    recording = tmp / "RecordingManager.swift"
    recording.write_text(
        "\n".join(line for line in (app / recording.name).read_text().splitlines()
                  if line not in {"import PlaudBleSDK", "import PlaudDeviceBasicSDK"}) + "\n"
    )
    runner = tmp / "Harness.swift"
    runner.write_text(harness.replace("CALLBACKS", "\n\n".join(callbacks)))
    executable = tmp / "check"
    subprocess.run(["swiftc", str(recording), str(runner), "-o", str(executable)], check=True)
    subprocess.run([str(executable)], check=True)
