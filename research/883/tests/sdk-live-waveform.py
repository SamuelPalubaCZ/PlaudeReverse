"""Check the iOS template's live indicator with synthetic updates and no recorder."""
from pathlib import Path
import re
import subprocess
import sys
import tempfile


def methods(file, names):
    source = file.read_text()
    return "\n\n".join(
        re.search(rf"^    func {name}\(.*?^    }}", source, re.M | re.S)[0]
        for name in names
    )


managers = Path(sys.argv[1]) / "ios/PlaudTemplateApp/Managers"
recording_methods = methods(
    managers / "RecordingManager.swift",
    ("handlePcmData", "startWaveformTimer", "stopWaveformTimer", "handleRecordPause"),
)
device_callback = methods(managers / "DeviceManager.swift", ("blePcmData",))

swift = r'''
import Foundation

enum RecordingState: Equatable {
    case recording
    case paused(sessionId: Int)
}
final class FixtureSubject<T> {
    var values: [T] = []
    func send(_ value: T) { values.append(value) }
}
final class JXRecordVolumer {
    static let shared = JXRecordVolumer()
    func averageVolume(_ data: Data) -> Int { Int(data.first ?? 0) }
}
final class RecordingManager {
    static let shared = RecordingManager()
    private var latestLevel: Float = 0
    private var waveformTimer: Timer?
    let waveformSubject = FixtureSubject<Float>()
    let stateSubject = FixtureSubject<RecordingState>()
    RECORDING_METHODS
}
final class DeviceManager {
    DEVICE_CALLBACK
}
func observeTicks(_ count: Int) -> [Float] {
    let events = RecordingManager.shared.waveformSubject
    let start = events.values.count
    let deadline = Date().addingTimeInterval(2)
    while events.values.count < start + count && Date() < deadline {
        RunLoop.main.run(until: Date().addingTimeInterval(0.01))
    }
    precondition(events.values.count >= start + count, "Missing timer ticks")
    return Array(events.values[start ..< start + count])
}

let manager = RecordingManager.shared
let device = DeviceManager()
manager.startWaveformTimer()
precondition(observeTicks(2) == [0, 0])
device.blePcmData(sessionId: 10, millsec: 100, pcmData: Data([45]), isMusic: false)
precondition(observeTicks(4) == [0.5, 0.5, 0.5, 0.5])
print("PASS: the last nonzero level repeats across timer ticks without new PCM")
manager.handleRecordPause(sessionId: 10)
precondition(observeTicks(2) == [0.5, 0.5])
precondition(manager.stateSubject.values.last == .paused(sessionId: 10))
print("PASS: publishing paused does not stop or clear the level timer")
device.blePcmData(sessionId: 11, millsec: 0, pcmData: Data([90]), isMusic: true)
precondition(observeTicks(2) == [1, 1])
print("PASS: an injected callback from a different session updates the displayed level")
manager.stopWaveformTimer()
manager.startWaveformTimer()
precondition(observeTicks(2) == [0, 0])
manager.stopWaveformTimer()
print("PASS: stopping the timer clears the last level for a later start")
print("No actual PCM decoder, device, Bluetooth, audio file or UIKit used.")
'''
with tempfile.TemporaryDirectory() as work:
    runner = Path(work) / "Waveform.swift"
    runner.write_text(swift.replace("RECORDING_METHODS", recording_methods).replace("DEVICE_CALLBACK", device_callback))
    subprocess.run(["swift", str(runner)], check=True, timeout=15)
