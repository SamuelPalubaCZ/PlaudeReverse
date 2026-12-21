#!/usr/bin/env python3
"""Replay ordinary export responses through the three published iOS bridges."""
import argparse
from pathlib import Path
import subprocess
import tempfile

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("wrappers", type=Path)
args = parser.parse_args()
sources = {
    "Flutter": "embedded-flutter/plugins/plaud_sdk/ios/Classes/PlaudSdkPlugin.swift",
    "React Native": "embedded-react-native/modules/plaud-sdk/ios/PlaudSdkModule.swift",
    "Capacitor": "embedded-capacitor/ios/PlaudPlugin/Sources/PlaudPlugin/PlaudSdkPlugin.swift",
}
common = r"""
import Foundation

enum AudioExportFormat { case pcm, mp3, wav, opus }
protocol AudioExportCallback {}
typealias FlutterResult = (Any?) -> Void
struct FlutterError {
    let code: String
    let message: String
    let details: Any?
}
final class Promise {
    var replies: [Any?] = []
    func resolve(_ data: Any?) { replies.append(data) }
    func reject(_ code: String, _ message: String) { replies.append(message) }
}
final class CAPPluginCall {
    var replies: [Any?] = []
    func resolve(_ data: Any?) { replies.append(data) }
    func reject(_ message: String) { replies.append(message) }
}
"""
for name, path in sources.items():
    source = (args.wrappers / path).read_text()
    format_indent = "    " if name == "Capacitor" else "  "
    start = source.index("private static func exportFormat(")
    end = source.index("\n" + format_indent + "}", start) + len(format_indent) + 2
    format_method = source[start:end]
    start = source.index("private final class ExportCallbackBridge:")
    end = source.index("\n}", start) + 2
    bridge = source[start:end]

    if name == "Capacitor":
        owner = "PlaudSdkPlugin"
        call = "let sink = CAPPluginCall(); let bridge = ExportCallbackBridge(sessionId: 42, call: sink, plugin: owner)"
        replies = "sink.replies"
    elif name == "React Native":
        owner = "PlaudSdkController"
        call = "let sink = Promise(); let bridge = ExportCallbackBridge(sessionId: 42, promise: sink, controller: owner)"
        replies = "sink.replies"
    else:
        owner = "PlaudSdkController"
        call = "var replies: [Any?] = []; let bridge = ExportCallbackBridge(sessionId: 42, result: { replies.append($0) }, controller: owner)"
        replies = "replies"

    program = common + f"""
private final class {owner} {{
    var finishes = 0
    var events = 0
    func emitEvent(_ event: String, _ data: [String: Any?]) {{ events += 1 }}
    func notify(_ event: String, _ data: [String: Any]) {{ events += 1 }}
    func finishExport(_ bridge: ExportCallbackBridge) {{ finishes += 1 }}
    {format_method}

    static func verifyFormat() {{
        precondition(exportFormat(from: "WAV") == .wav)
        precondition(exportFormat(from: "pcm") == .pcm)
        precondition(exportFormat(from: "opus") == .opus)
        for raw: String? in [nil, "ogg", " wav ", ""] {{
            precondition(exportFormat(from: raw) == .mp3)
        }}
    }}
}}

{bridge}

@main
struct Runner {{
    static func main() {{
        {owner}.verifyFormat()
        print("{name}: explicit WAV/PCM/Opus survives; omitted, Ogg, padded WAV and empty format map to MP3")
        let owner = {owner}()
        {call}
        // No callback yet, then progress, then two terminal notifications from the fake SDK.
        precondition({replies}.isEmpty && owner.finishes == 0)
        bridge.onProgress(10, message: "in progress")
        precondition({replies}.isEmpty && owner.events == 1)
        bridge.onComplete(outputPath: "/synthetic/clip.mp3")
        bridge.onError("synthetic trailing error")
        let success = {replies}.first as? [String: Any]
        precondition(success?["sessionId"] as? Int == 42)
        precondition(success?["outputPath"] as? String == "/synthetic/clip.mp3")
        precondition({replies}.count == 2 && owner.finishes == 2)
        print("{name}: bridge forwards both synthetic terminal callbacks to the host, with no first-result guard")
    }}
}}
"""
    with tempfile.TemporaryDirectory(prefix="plaud-wrapper-export-") as directory:
        temp = Path(directory)
        source_file = temp / "Harness.swift"
        source_file.write_text(program)
        runner = temp / "check"
        subprocess.run(["swiftc", "-parse-as-library", str(source_file), "-o", str(runner)], check=True)
        subprocess.run([str(runner)], check=True)
