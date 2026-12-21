#!/usr/bin/env python3
"""Exercise Offscribe iOS export copying and cleanup without iOS or real recordings."""
import argparse
from pathlib import Path
import re
import subprocess
import tempfile

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("offscribe", type=Path)
args = parser.parse_args()
source = (args.offscribe / "iosApp/Offscribe/Recording/RecordingExport.swift").read_text()


def method(name):
    start = re.search(rf"^    .*func {name}\(", source, re.MULTILINE).start()
    end = source.index("\n    }", start) + len("\n    }")
    return source[start:end]


policy = "\n".join(line for line in source.splitlines() if re.match(
    r"    nonisolated static let keep(?:AtStart|OnNew):", line
))
methods = "\n".join(method(name) for name in ("clear", "newFolder", "copyAudio"))

harness = r"""
import Foundation

struct SpeechToTextError: Error { let message: String }
struct TranscriptExport {
    static let shared = TranscriptExport()
    func fileName(title: String, fileExtension: String) -> String {
        "\(title).\(fileExtension)"
    }
}

enum RecordingExport {
    static var dir: URL {
        URL(fileURLWithPath: CommandLine.arguments[1]).appendingPathComponent("export")
    }
    POLICY
    METHODS
}

let workspace = RecordingExport.dir.deletingLastPathComponent()
let input = workspace.appendingPathComponent("audio.ogg")
let archive = workspace.appendingPathComponent("saved.ogg")
let manager = FileManager.default
let bytes = Data([0, 1, 200, 3])
try bytes.write(to: input)

let staged = try RecordingExport.copyAudio(title: "sample", audioURL: input)
let stagedFolder = staged.deletingLastPathComponent()
precondition(staged.pathExtension == "ogg")
let stagedBytes = try Data(contentsOf: staged)
precondition(stagedBytes == bytes)
try manager.copyItem(at: staged, to: archive)
print("PASS Audio export copies local bytes and file extension without re-encoding")

let second = try RecordingExport.copyAudio(title: "sample", audioURL: input)
precondition(staged != second && manager.fileExists(atPath: staged.path))
print("PASS Two exports of the same title are staged at different paths")

try manager.setAttributes([.modificationDate: Date(timeIntervalSinceNow: -90 * 60)],
                          ofItemAtPath: stagedFolder.path)
RecordingExport.clear(keep: RecordingExport.keepAtStart)
precondition(manager.fileExists(atPath: staged.path))
_ = try RecordingExport.copyAudio(title: "third", audioURL: input)
precondition(!manager.fileExists(atPath: staged.path))
let archivedBytes = try Data(contentsOf: archive)
precondition(archivedBytes == bytes)
print("PASS A 90-minute-old export survives startup cleanup but is removed by a new export")
print("PASS Saved copies outside the staging folder remain byte-identical")
"""

with tempfile.TemporaryDirectory(prefix="offscribe-export-") as directory:
    tmp = Path(directory)
    main = tmp / "main.swift"
    main.write_text(harness.replace("POLICY", policy).replace("METHODS", methods))
    runner = tmp / "check"
    subprocess.run(["swiftc", str(main), "-o", str(runner)], check=True)
    subprocess.run([str(runner), str(tmp)], check=True)
