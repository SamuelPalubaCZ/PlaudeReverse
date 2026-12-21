#!/usr/bin/env python3
"""Exercise Bounce's real local highlight timing without a phone or recorder."""
import argparse
from pathlib import Path
import subprocess
import tempfile

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("bounce", type=Path)
args = parser.parse_args()
app = args.bounce / "app/Bounce"
source = (app / "State/AppModel.swift").read_text()
start = source.index("    func addHighlight()")
end = source.index("\n    }", start) + len("\n    }")
highlight_action = source[start:end]

harness = r"""
import Foundation

struct Recording {
    let id: String
    let sessionId: Int
    let duration: TimeInterval
    var highlights: [TimeInterval]?
}

@MainActor
final class RecordingStore {
    static let shared = RecordingStore()
    var recordings: [Recording] = []

    func update(id: String, _ apply: (inout Recording) -> Void) {
        let index = recordings.firstIndex { $0.id == id }!
        apply(&recordings[index])
    }
}

@MainActor
final class WatchBridge {
    static let shared = WatchBridge()
    func publish() {}
}

enum RecordingState {
    case recording(sessionId: Int, startedAt: Date)
    case paused
}

@MainActor
final class AppModel {
    var recordingState: RecordingState = .paused
    var currentHighlightCount = 0

    ACTION
}

@main
struct Runner {
    @MainActor static func main() {
        let highlights = HighlightStore.shared
        let store = RecordingStore.shared
        let app = AppModel()
        let id = 42

        // Model a 40-second pause in the first 55 wall-clock seconds.
        let start = Date(timeIntervalSinceNow: -55)
        app.recordingState = .recording(sessionId: id, startedAt: start)
        app.addHighlight()
        precondition(app.currentHighlightCount == 1)
        app.recordingState = .paused
        app.addHighlight()
        precondition(highlights.count(forSessionId: id) == 1)
        print("PASS A paused state ignores the app-side mark action")

        store.recordings = [Recording(id: "synthetic", sessionId: id, duration: 25, highlights: nil)]
        precondition(highlights.applyIfAvailable(to: "synthetic", sessionId: id))
        let localOffset = store.recordings[0].highlights!.single!
        precondition((54.9..<56.0).contains(localOffset))
        precondition(localOffset > store.recordings[0].duration)
        print("PASS The app-side mark uses wall-clock elapsed time and can exceed actual audio duration")

        highlights.add(1, forSessionId: 99)
        highlights.add(1.25, forSessionId: 99)
        highlights.add(1.5, forSessionId: 99)
        precondition(highlights.count(forSessionId: 99) == 2)
        print("PASS Marks under 0.5 seconds apart are merged, while exactly 0.5 seconds stays distinct")
    }
}

extension Array {
    var single: Element? { count == 1 ? first : nil }
}
"""

with tempfile.TemporaryDirectory(prefix="bounce-highlight-") as directory:
    tmp = Path(directory)
    source_file = tmp / "Harness.swift"
    source_file.write_text(harness.replace("ACTION", highlight_action))
    runner = tmp / "check"
    subprocess.run(["swiftc", str(source_file), str(app / "Transcription/HighlightStore.swift"),
                    "-o", str(runner)], check=True)
    subprocess.run([str(runner)], check=True)
