#!/usr/bin/env python3
"""Test Offscribe iOS's local deletion and bookkeeping on temporary files."""
from pathlib import Path
import subprocess
import sys
import tempfile

offscribe = Path(sys.argv[1])
store = (offscribe / "iosApp/Offscribe/Recording/RecordingStore.swift").read_text()
start = store.index("    func delete(_ id:")
methods = store[start:store.index("\n    /// Writes the transcript", start)]

harness = r"""
import Foundation
struct DeletedPlaudRecordings: Equatable {
    let entries: Set<String>
    static let companion = Self(entries: [])
    let FILE = "plaud-geloescht.txt"
    func decode(text: String?) -> Self {
        Self(entries: Set((text ?? "").split(separator: "\n").map(String.init)))
    }
    func encode() -> String { entries.sorted().joined(separator: "\n") }
    func adding(serial: String, sessionId: Int64) -> Self {
        Self(entries: entries.union(["\(serial)\t\(sessionId)"]))
    }
}
struct Info {
    enum Source { case plaud }
    let source = Source.plaud
    let plaudSerial: String? = "synthetic"
    let plaudSessionId: NSNumber? = 12
}
struct Store {
    let root: URL
    func prepareRoot() throws {
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
    }
    func dir(_ id: String) throws -> URL { root.appendingPathComponent(id) }
    func info(_ id: String) -> Info? { Info() }
    METHODS
}
let store = Store(root: URL(fileURLWithPath: CommandLine.arguments[1]))
let id = "synthetic-recording"
let folder = try store.dir(id)
let book = store.root.appendingPathComponent(DeletedPlaudRecordings.companion.FILE)
let files = FileManager.default
func makeRecording() throws {
    try files.createDirectory(at: folder, withIntermediateDirectories: false)
    try Data([1]).write(to: folder.appendingPathComponent("audio.ogg"))
}

try makeRecording()
try store.delete(id)
precondition(!files.fileExists(atPath: folder.path))
precondition(Store(root: store.root).deletedPlaud().entries == ["synthetic\t12"])
print("PASS: local deletion removes the directory and normally persists the exclusion for the next run")

try files.removeItem(at: book)
try files.createDirectory(at: book, withIntermediateDirectories: false)
try makeRecording()
do {
    try store.updateDeletedPlaud { $0.adding(serial: "synthetic", sessionId: 12) }
    preconditionFailure("The directory should prevent writing the exclusion")
} catch is CocoaError {}
try store.delete(id)
precondition(!files.fileExists(atPath: folder.path))
precondition(Store(root: store.root).deletedPlaud().entries.isEmpty)
print("PASS: local deletion succeeds even when the exclusion file cannot be written; after restart the exclusion is absent")
"""

with tempfile.TemporaryDirectory(prefix="offscribe-local-delete-") as work:
    program = Path(work) / "main.swift"
    program.write_text(harness.replace("METHODS", methods))
    subprocess.run(["swift", str(program), work], check=True)
