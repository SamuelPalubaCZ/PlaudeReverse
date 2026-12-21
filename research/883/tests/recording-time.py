#!/usr/bin/env python3
"""Compare recording timestamps in pinned Bounce and PLAUD iOS source."""
from pathlib import Path
import re
import subprocess
import sys
import tempfile

bounce, sdk = (Path(arg) for arg in sys.argv[1:])
bounce_recorder = (bounce / "app/Bounce/Device/RecordingManager.swift").read_text()
bounce_sync = (bounce / "app/Bounce/Device/SyncManager.swift").read_text()
sdk_recorder = (sdk / "ios/PlaudTemplateApp/Managers/RecordingManager.swift").read_text()

def method(source, name):
    return re.search(rf"^    (?:private )?(?:static )?func {name}\(.*?^    }}", source, re.M | re.S)[0]

anchor = method(bounce_recorder, "anchor").replace("private func ", "func ", 1)
plausible = method(bounce_recorder, "plausibleDate")
remote_file = re.search(r"^struct RemoteFile: Equatable \{.*?^}", bounce_sync, re.M | re.S)[0]
sdk_methods = "\n".join(method(sdk_recorder, name) for name in ("handleRecordStart", "handleRecordResume"))

stubs = """
import Foundation

struct BleFile {
    let sessionId: Int
    let sn = "fictional-recorder"
    let size = 100
    func duration() -> Int { 4_000 }
}
enum State {
    case recording(sessionId: Int, startedAt: Date)
}
final class StateLog {
    var values: [State] = []
    func send(_ state: State) { values.append(state) }
}
final class TemplateRecorder {
    let stateSubject = StateLog()
    func startWaveformTimer() {}
"""

checks = """
let now = Int(Date().timeIntervalSince1970)
let original = now - 20
let bounce = BounceRecorder()
let start = bounce.anchor(sessionId: original, startTime: 0)
precondition(start == Date(timeIntervalSince1970: Double(original)))
precondition(bounce.anchor(sessionId: original, startTime: now) == start)
precondition(bounce.anchor(sessionId: now + 3_600, startTime: original) == start)
let local = bounce.anchor(sessionId: 0, startTime: 0)
precondition(abs(local.timeIntervalSinceNow) < 1)
print("PASS: Bounce ignores invalid start fields and keeps its first anchor across a pause")

let archived = RemoteFile(BleFile(sessionId: 0))
let archivedFuture = RemoteFile(BleFile(sessionId: now + 3_600))
precondition(archived.createdAt.timeIntervalSince1970 == 0)
precondition(archivedFuture.createdAt.timeIntervalSinceNow > 3_590)
precondition(archived.duration == 4)
print("OBSERVED: Bounce library takes ID 0 as 1970 and accepts a future ID as creation time")

let template = TemplateRecorder()
template.handleRecordStart(sessionId: original, startTime: 0)
template.handleRecordResume(sessionId: original, startTime: 0)
await withCheckedContinuation { continuation in
    DispatchQueue.main.async { continuation.resume() }
}
precondition(template.stateSubject.values.count == 2)
guard case .recording(let firstId, let firstDate) = template.stateSubject.values[0],
      case .recording(let secondId, let secondDate) = template.stateSubject.values[1]
else { preconditionFailure("Missing recording states") }
precondition(firstId == secondId && firstDate == start && secondDate.timeIntervalSince1970 == 0)
print("OBSERVED: PLAUD's iOS template anchors a zero resume timestamp at 1970")
print("Simulated timestamps only; no recorder, clock change, network or real recording used.")
"""

with tempfile.TemporaryDirectory() as work:
    script = Path(work) / "VerifyRecordingTime.swift"
    script.write_text(
        stubs + sdk_methods + "\n}\n" + remote_file
        + "\nfinal class BounceRecorder {\n"
        + "    private var sessionAnchor: (sessionId: Int, startedAt: Date)?\n"
        + anchor + "\n" + plausible + "\n}\n" + checks,
        encoding="utf-8",
    )
    subprocess.run(["swift", str(script)], check=True)
