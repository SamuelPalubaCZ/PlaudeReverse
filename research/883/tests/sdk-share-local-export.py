#!/usr/bin/env python3
"""Exercise the iOS template's local export and Bounce's transcript staging on macOS."""
import argparse
from pathlib import Path
import subprocess
import tempfile
import wave

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("sdk", type=Path)
parser.add_argument("bounce", type=Path)
args = parser.parse_args()
ios = args.sdk / "ios/PlaudTemplateApp"

def member(path, signature):
    source = path.read_text()
    start = source.index(signature)
    end = source.index("\n    }", start)
    return source[start:end + len("\n    }")]

resolver = member(ios / "Storage/RecordingStore.swift", "    func resolveAbsolutePath(")
exporter = member(ios / "Managers/SyncManager.swift", "    func exportAudio(_ file:")
bounce = member(args.bounce / "app/Bounce/UI/Detail/RecordingDetailView.swift",
                "    private var transcriptFileURL:")

harness = r"""
import Foundation

enum SyncError: Error { case fileNotSynced }
final class RecordingStore {
    static let shared = RecordingStore()
    let docsDir = URL(fileURLWithPath: CommandLine.arguments[1], isDirectory: true)
    var allFiles: [RecordingFile] = []
    var requestedFormat = "mp3"
    RESOLVER
}

final class SyncManager {
    EXPORTER
}

struct Note { let displayTitle: String; let text: String }
struct Format {
    let fileExtension = "md"
    func render(_ note: Note) -> String? { note.text }
}
final class DeliverySettings {
    static let shared = DeliverySettings()
    let transcriptFormat = Format()
}
struct BounceShare {
    let current: Note
    var url: URL? { transcriptFileURL }
    BOUNCE
}

@main
struct Runner {
    static func main() throws {
        let store = RecordingStore.shared
        let actual = RecordingFile(
            id: "local", sessionId: 123, deviceSN: "synthetic", name: "Synthetic",
            duration: 0.1, createdAt: Date(), syncedAt: Date(), localPath: "sample.wav",
            summaryText: nil, transcriptJSON: nil)
        let expected = try Data(contentsOf: store.docsDir.appendingPathComponent("sample.wav"))
        let sync = SyncManager()
        for preference in ["mp3", "wav", "opus"] {
            store.requestedFormat = preference
            var shared: URL?
            sync.exportAudio(actual) { shared = try? $0.get() }
            let url = shared!
            let bytes = try Data(contentsOf: url)
            precondition(url.lastPathComponent == "sample.wav" && bytes == expected)
        }
        print("PASS Sharing returned the same existing WAV for all three simulated preferences")

        var stale = actual
        stale.localPath = "missing.wav"
        store.allFiles = [actual]
        var recovered: URL?
        sync.exportAudio(stale) { recovered = try? $0.get() }
        precondition(recovered?.lastPathComponent == "sample.wav")
        print("PASS A stale detail record can resolve the current local file by library id")

        let copy = store.docsDir.appendingPathComponent("independent.wav")
        try FileManager.default.copyItem(at: recovered!, to: copy)
        try FileManager.default.removeItem(at: recovered!)
        var failed = false
        sync.exportAudio(actual) {
            if case .failure(SyncError.fileNotSynced) = $0 { failed = true }
        }
        precondition(failed)
        let remaining = try Data(contentsOf: copy)
        precondition(remaining == expected)
        print("PASS A missing source fails to share; an independent copy retains all bytes")

        let prefix = "Synthetic-Bounce-" + UUID().uuidString
        let first = BounceShare(current: Note(displayTitle: prefix + "/Title", text: "first synthetic note")).url!
        defer { try? FileManager.default.removeItem(at: first) }
        let second = BounceShare(current: Note(displayTitle: prefix + "-Title", text: "second synthetic note")).url!
        precondition(first == second)
        let replaced = try String(contentsOf: first, encoding: .utf8)
        precondition(replaced == "second synthetic note")
        print("OBSERVED Bounce's two sanitized titles produce one temporary transcript path")
    }
}
"""

with tempfile.TemporaryDirectory(prefix="plaud-local-share-") as dirname:
    tmp = Path(dirname)
    fixture = tmp / "sample.wav"
    with wave.open(str(fixture), "wb") as w:
        w.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        w.writeframes(b"\x00\x01" * 1600)
    source = tmp / "Harness.swift"
    source.write_text(harness.replace("RESOLVER", resolver).replace("EXPORTER", exporter)
                      .replace("BOUNCE", bounce))
    runner = tmp / "test"
    subprocess.run(["swiftc", "-parse-as-library", str(source),
                    str(ios / "Models/RecordingFile.swift"), "-o", str(runner)], check=True)
    subprocess.run([str(runner), str(tmp)], check=True)
    with wave.open(str(tmp / "independent.wav"), "rb") as w:
        assert (w.getframerate(), w.getnframes()) == (16000, 1600)
    print("PASS The independent WAV still contains exactly 1600 frames at 16 kHz")
