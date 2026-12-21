#!/usr/bin/env python3
"""Exercise the iOS settings handler with a synthetic exporter and share sheet."""
from pathlib import Path
import subprocess
import sys
import tempfile

root = Path(sys.argv[1])
settings = (root / "ios/PlaudTemplateApp/UI/Settings/SettingsViewController.swift").read_text()
signature = "    @objc private func exportLogsTapped()"
start = settings.index(signature)
end = settings.index("\n    }", start) + len("\n    }")
handler = settings[start:end].replace("@objc private func", "func", 1)

harness = r"""
import Foundation

enum ProbeError: Error { case exportFailed }

enum Fixture {
    static var events: [String] = []
    static var shouldFail = false
    static var sourcePresent = true
    static let package = URL(fileURLWithPath: "/synthetic/package.plaud")
}

enum PlaudLogEncryption {
    static func exportEncryptedLogFile() throws -> URL {
        Fixture.events.append("prepare")
        if Fixture.shouldFail || !Fixture.sourcePresent { throw ProbeError.exportFailed }
        return Fixture.package
    }
}

enum PlaudLogRedirect {
    static func deleteAllLogFiles() {
        Fixture.events.append("clear")
        Fixture.sourcePresent = false
    }
}

final class Popover { var sourceView: Int? }

final class UIActivityViewController {
    let popoverPresentationController: Popover? = Popover()
    init(activityItems: [URL], applicationActivities: [Int]?) {
        precondition(activityItems == [Fixture.package])
        Fixture.events.append("share sheet")
    }
}

struct UIAlertAction {
    enum Style { case `default` }
    init(title: String, style: Style) {}
}

final class UIAlertController {
    enum Style { case alert }
    init(title: String, message: String, preferredStyle: Style) {
        precondition(title == "Export Failed")
    }
    func addAction(_ action: UIAlertAction) {}
}

final class Settings {
    let logsExportButton = 1
    func present(_ controller: AnyObject, animated: Bool) {
        Fixture.events.append(controller is UIActivityViewController ? "present share" : "present error")
    }
    HANDLER
}

let settings = Settings()
Fixture.shouldFail = true
settings.exportLogsTapped()
precondition(Fixture.events == ["prepare", "present error"] && Fixture.sourcePresent)
print("PASS: bundle preparation failure shows the error and keeps the source logs")

Fixture.events = []
Fixture.shouldFail = false
settings.exportLogsTapped()
precondition(Fixture.events == ["prepare", "clear", "share sheet", "present share"])
precondition(!Fixture.sourcePresent)
print("PASS: the source logs are cleared before the share sheet is even created")

// No destination is selected. Run the same handler again against the empty fixture.
Fixture.events = []
settings.exportLogsTapped()
precondition(Fixture.events == ["prepare", "present error"])
print("PASS: cancelling the synthetic share cannot defer the cleanup or regenerate from the old source")
"""

with tempfile.TemporaryDirectory(prefix="plaud-log-export-") as directory:
    program = Path(directory) / "main.swift"
    program.write_text(harness.replace("HANDLER", handler))
    subprocess.run(["swift", str(program)], check=True)
