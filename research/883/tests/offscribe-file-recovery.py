#!/usr/bin/env python3
"""Exercise Offscribe iOS file operations on synthetic files, without an app or recorder."""
import argparse
from pathlib import Path
import subprocess
import tempfile

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("offscribe", type=Path, help="path to the Offscribe source checkout")
args = parser.parse_args()
source = (args.offscribe / "iosApp/Offscribe/Plaud/PlaudRecordingFiles.swift").read_text()
store = (args.offscribe / "iosApp/Offscribe/Recording/RecordingStore.swift").read_text()


def method(name):
    """Select the full upstream method, whose closing brace uses four spaces."""
    modifier = "private static " if name == "size" else ""
    start = source.index(f"    {modifier}func {name}(")
    end = source.index("\n    }", start) + len("\n    }")
    return source[start:end]


methods = "\n".join(
    method(name)
    for name in ("isDownloaded", "partialLength", "append", "complete", "closeOutput", "size")
)

def store_method(signature):
    start = store.index(signature)
    end = store.index("\n    }", start) + len("\n    }")
    return store[start:end]

store_methods = "\n".join(
    store_method(signature)
    for signature in ("    private static func plaudState(", "    func audioURL(")
)

harness = r"""
import Foundation

struct SpeechToTextError: Error { let message: String }
struct KotlinByteArray { let data: Data }
struct RecordingFiles {
    static let shared = RecordingFiles()
    let PLAUD_ORIGINAL = "plaud.bin"
    let PLAUD_PARTIAL = "plaud.bin.part"
    let PLAUD_AUDIO = "audio.ogg"
    let AUDIO = "audio.wav"
}
struct StoredRecording { enum PlaudState { case incomplete, notConverted, ready } }
struct Store {
    let root: URL
    func dir(_ id: String) throws -> URL { root.appendingPathComponent(id) }
    func state(_ id: String) throws -> StoredRecording.PlaudState { Self.plaudState(try dir(id)) }
    STORE_METHODS
}

final class Disk {
    let dir: URL
    private var output: (url: URL, handle: FileHandle)?
    static let checkValueFile = "plaud-pruefwert.txt"
    init(_ dir: URL) { self.dir = dir }
    func folder(serial: String, sessionId: Int64) -> URL? { dir }
    func create(serial: String, sessionId: Int64, startedAtSeconds: Int64) throws -> URL {
        dir
    }
    // Upstream methods are inserted here.
    METHODS
}

let serial = "synthetic"
let id: Int64 = 7
let dir = URL(fileURLWithPath: CommandLine.arguments[1], isDirectory: true)
let partial = dir.appendingPathComponent(RecordingFiles.shared.PLAUD_PARTIAL)
let original = dir.appendingPathComponent(RecordingFiles.shared.PLAUD_ORIGINAL)
let check = dir.appendingPathComponent(Disk.checkValueFile)
let disk = Disk(dir)
try disk.append(serial: serial, sessionId: id, startedAtSeconds: 1, offset: 0,
                bytes: KotlinByteArray(data: Data([1, 2])))
disk.closeOutput()
let reopened = Disk(dir)
precondition(reopened.partialLength(serial: serial, sessionId: id) == 2)
precondition(!reopened.isDownloaded(serial: serial, sessionId: id, sizeBytes: 4))
do {
    try reopened.append(serial: serial, sessionId: id, startedAtSeconds: 1, offset: 1,
                        bytes: KotlinByteArray(data: Data([9])))
    preconditionFailure("Accepted an append at the wrong offset")
} catch is SpeechToTextError {}
try reopened.append(serial: serial, sessionId: id, startedAtSeconds: 1, offset: 2,
                    bytes: KotlinByteArray(data: Data([3, 4])))
reopened.closeOutput()
print("PASS Partial survives closing and reopening the file store; incorrect append offset rejected")

try Disk(dir).complete(serial: serial, sessionId: id, sizeBytes: 4, tailCheck: -1)
let originalBytes = try Data(contentsOf: original)
precondition(originalBytes == Data([1, 2, 3, 4]))
precondition(!FileManager.default.fileExists(atPath: partial.path))
precondition(!FileManager.default.fileExists(atPath: check.path))
print("PASS Complete-size partial can be promoted without a tail-check sidecar")

try Data([1]).write(to: original)
precondition(Disk(dir).isDownloaded(serial: serial, sessionId: id, sizeBytes: 4))
print("PASS A shortened original still returns isDownloaded == true")

try FileManager.default.removeItem(at: original)
try Data([9, 8, 7, 6]).write(to: partial)
try FileManager.default.createDirectory(at: check, withIntermediateDirectories: false)
try Disk(dir).complete(serial: serial, sessionId: id, sizeBytes: 4, tailCheck: 0x1234)
let promotedBytes = try Data(contentsOf: original)
precondition(promotedBytes == Data([9, 8, 7, 6]))
precondition(!FileManager.default.fileExists(atPath: partial.path))
print("PASS Failure writing the tail-check sidecar leaves the original promoted and returns success")

let library = Store(root: dir)
let root = dir.appendingPathComponent("recording")
try FileManager.default.createDirectory(at: root, withIntermediateDirectories: false)
let rendered = root.appendingPathComponent(RecordingFiles.shared.PLAUD_AUDIO)
let tempAudio = root.appendingPathComponent("audio.ogg.neu")
try Data([1]).write(to: tempAudio)
let temporaryOnly = try library.state("recording")
precondition(temporaryOnly == .incomplete)

try Data([1]).write(to: root.appendingPathComponent(RecordingFiles.shared.PLAUD_ORIGINAL))
let originalOnly = try library.state("recording")
precondition(originalOnly == .notConverted)

try Data().write(to: rendered)
let empty = try library.state("recording")
precondition(empty == .ready)
print("PASS iOS: transient output is ignored; the final audio name is enough for readiness even at zero bytes")

try FileManager.default.removeItem(at: rendered)
try FileManager.default.createDirectory(at: rendered, withIntermediateDirectories: false)
try Data([1]).write(to: root.appendingPathComponent(RecordingFiles.shared.AUDIO))
let directory = try library.state("recording")
let selected = try library.audioURL("recording")
precondition(directory == .ready && selected.path == rendered.path)
print("PASS iOS: a directory named audio.ogg is treated as ready and takes precedence over an existing WAV")
"""

with tempfile.TemporaryDirectory(prefix="offscribe-file-recovery-") as directory:
    tmp = Path(directory)
    main = tmp / "main.swift"
    main.write_text(harness.replace("STORE_METHODS", store_methods).replace("METHODS", methods))
    runner = tmp / "check"
    subprocess.run(["swiftc", "-suppress-warnings", str(main), "-o", str(runner)], check=True)
    subprocess.run([str(runner), str(tmp)], check=True)
