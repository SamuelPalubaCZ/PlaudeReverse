"""Run Bounce's checkpoint logic in an isolated cache with synthetic data."""
from pathlib import Path
import subprocess
import sys
import tempfile

root = Path(sys.argv[1])
relative_path = "app/Bounce/Transcription/LiveSessionCheckpoint.swift"
source = (root / relative_path).read_text()
start = source.index("        directory = FileManager.default")
end = source.index("\n        try?", start)
source = (
    source[:start]
    + "        directory = URL(fileURLWithPath: CommandLine.arguments[1], isDirectory: true)"
    + source[end:]
)

harness = r'''
struct TranscriptSegment: Codable, Sendable {
    let text: String
}

struct Transcript {
    let segments: [TranscriptSegment]
    let localeIdentifier: String
    let createdAt: Date
    var isPreview: Bool? = nil
}

struct Recording {
    let deviceSN: String
    var transcript: Transcript?
}

@MainActor final class RecordingStore {
    static let shared = RecordingStore()
    var rows: [String: Recording] = [:]
    var updatesBeforeMutation: (() -> Void)?

    func recording(id: String) -> Recording? { rows[id] }
    func update(id: String, _ apply: (inout Recording) -> Void) {
        updatesBeforeMutation?()
        guard var row = rows[id] else { return }
        apply(&row)
        rows[id] = row
    }
}

enum TranscribeLog {
    static func log(_ message: String) {}
}

@MainActor func verify() throws {
    let store = LiveSessionCheckpoint.shared
    let cache = URL(fileURLWithPath: CommandLine.arguments[1], isDirectory: true)

    func bytes(_ string: String) -> Data { Data(string.utf8) }
    func read(_ session: Int) -> String? {
        store.partialAudio(forSessionId: session).flatMap { String(data: $0, encoding: .utf8) }
    }

    let record = LiveSessionCheckpoint.Record(
        sessionId: 1, segments: [TranscriptSegment(text: "synthetic segment")],
        transcribedPCMBytes: 32_000, localeIdentifier: "cs-CZ", updatedAt: Date()
    )
    store.save(record)
    let restored = store.record(forSessionId: 1)
    precondition(restored?.segments.first?.text == "synthetic segment")
    precondition(restored?.transcribedPCMBytes == 32_000)
    print("stored text and PCM position -> restored")

    let initial = store.appendPartialAudio(bytes("AA00"), forSessionId: 1, alreadyWritten: 0)
    let extended = store.appendPartialAudio(bytes("AABBCC"), forSessionId: 1, alreadyWritten: initial)
    precondition(initial == 4 && extended == 6 && read(1) == "AA00CC")
    print("updated prefix AABBCC -> cache AA00CC after append")

    store.discardPartialAudio(sessionId: 1)
    precondition(read(1) == nil && store.record(forSessionId: 1) != nil)
    let sameSize = store.appendPartialAudio(bytes("AABBCC"), forSessionId: 1, alreadyWritten: extended)
    precondition(sameSize == 6 && read(1) == nil)
    print("missing cache, unchanged size -> cursor 6, cache still missing")
    let grown = store.appendPartialAudio(bytes("AABBCCD"), forSessionId: 1, alreadyWritten: sameSize)
    precondition(grown == 7 && read(1) == "AABBCCD")
    print("missing cache, new bytes -> full cache rebuilt")

    var stale = record
    stale.sessionId = 2
    stale.updatedAt = Date(timeIntervalSinceNow: -90_000)
    store.save(stale)
    _ = store.appendPartialAudio(bytes("stale"), forSessionId: 2, alreadyWritten: 0)
    _ = store.appendPartialAudio(bytes("orphaned"), forSessionId: 3, alreadyWritten: 0)
    let orphan = cache.appendingPathComponent("3.dat")
    try FileManager.default.setAttributes(
        [.modificationDate: stale.updatedAt], ofItemAtPath: orphan.path
    )
    store.pruneStale(keeping: 1)
    precondition(read(2) == nil && store.record(forSessionId: 2) == nil)
    precondition(read(3) == "orphaned")
    print("stale paired files removed; equally old audio-only file retained")

    var existingRecord = record
    existingRecord.sessionId = 4
    store.save(existingRecord)
    var missingRecord = record
    missingRecord.sessionId = 5
    store.save(missingRecord)
    let previews = LiveTranscriptStore.shared
    let library = RecordingStore.shared
    let authoritative = Transcript(segments: [TranscriptSegment(text: "complete transcript")],
                                   localeIdentifier: "cs-CZ", createdAt: Date())
    library.rows["existing"] = Recording(deviceSN: "test-device", transcript: authoritative)
    precondition(!previews.applyIfAvailable(to: "existing", sessionId: 4))
    precondition(store.record(forSessionId: 4) == nil)
    precondition(library.rows["existing"]?.transcript?.segments.first?.text == "complete transcript")
    print("existing transcript preserved and its redundant checkpoint removed")

    precondition(!previews.applyIfAvailable(to: "unavailable", sessionId: 5))
    library.rows["unavailable"] = Recording(deviceSN: "test-device", transcript: nil)
    precondition(!previews.applyIfAvailable(to: "unavailable", sessionId: 5))
    precondition(store.record(forSessionId: 5) == nil)
    print("missing target row consumes the recovered preview and removes its disk copy")

    library.rows["new"] = Recording(deviceSN: "test-device", transcript: nil)
    library.updatesBeforeMutation = {
        precondition(store.record(forSessionId: 1) == nil && read(1) == nil)
        precondition(library.rows["new"]?.transcript == nil)
    }
    precondition(previews.applyIfAvailable(to: "new", sessionId: 1))
    precondition(library.rows["new"]?.transcript?.segments.first?.text == "synthetic segment")
    precondition(library.rows["new"]?.transcript?.isPreview == true)
    print("checkpoint files are removed before the catalog preview mutation")
}

try await MainActor.run { try verify() }
'''

print(f"{relative_path} · pinned Bounce revision 2412335dfa0a8eae618d5d536e0f78621cdf6976", flush=True)
print("Actual persistence methods, temporary cache, synthetic text and opaque bytes.", flush=True)
with tempfile.TemporaryDirectory() as folder:
    tmp = Path(folder)
    swift_file = tmp / "main.swift"
    preview_source = (root / "app/Bounce/Transcription/LiveTranscriptStore.swift").read_text()
    swift_file.write_text(source + "\n" + preview_source + "\n" + harness)
    subprocess.run(["swift", str(swift_file), str(tmp / "cache")], check=True)
