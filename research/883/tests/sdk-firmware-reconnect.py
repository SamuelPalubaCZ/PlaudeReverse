#!/usr/bin/env python3
"""Replay firmware-sheet reconnect events without SDK credentials, BLE or installation."""
import argparse
from pathlib import Path
import subprocess
import tempfile

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("sdk", type=Path)
sdk = parser.parse_args().sdk
source = (sdk / "ios/PlaudTemplateApp/UI/Settings/FirmwareUpdateSheetViewController.swift").read_text()
start = source.index("    private func waitForReconnect()")
end = source.rindex("\n}")
methods = source[start:end]
methods = methods.replace(".now() + 60", ".now() + 0.25").replace(".now() + 1.5", ".now() + 0.01")

harness = r"""
import Combine
import Foundation

enum State {
    case connected, disconnected, scanning, failed
}

final class Label { var text: String? }
final class DeviceManager {
    let connectionStatePublisher = CurrentValueSubject<State, Never>(.connected)
}

final class Sheet {
    let deviceManager = DeviceManager()
    let descriptionLabel = Label()
    let statusLabel = Label()
    var cancellables: Set<AnyCancellable> = []
    var presentingViewController: Bool? = true
    var isModalInPresentation = true
    var otaSuccess: Bool
    var otaVersion = "1.1.7"
    var otaError: String? = "synthetic failure"
    var completion: Bool?
    var onComplete: ((Bool, String) -> Void)?

    init(success: Bool) {
        otaSuccess = success
        onComplete = { [weak self] success, _ in self?.completion = success }
    }

    func begin() { waitForReconnect() }
    func dismiss(animated: Bool, completion: () -> Void) {
        presentingViewController = nil
        completion()
    }

    METHODS
}

@main
struct Runner {
    static func main() {
        let normal = Sheet(success: true)
        normal.begin()
        normal.deviceManager.connectionStatePublisher.send(.disconnected)
        normal.deviceManager.connectionStatePublisher.send(.scanning)
        normal.deviceManager.connectionStatePublisher.send(.connected)
        RunLoop.main.run(until: Date().addingTimeInterval(0.06))
        precondition(normal.completion == true)
        print("PASS A full disconnect, scan and reconnect completes the sheet")

        let repeated = Sheet(success: true)
        repeated.begin()
        repeated.deviceManager.connectionStatePublisher.send(.connected)
        RunLoop.main.run(until: Date().addingTimeInterval(0.06))
        precondition(repeated.completion == true)
        print("OBSERVED A duplicate connected event also completes it, without a prior disconnect")

        let missing = Sheet(success: true)
        missing.begin()
        missing.deviceManager.connectionStatePublisher.send(.disconnected)
        RunLoop.main.run(until: Date().addingTimeInterval(0.36))
        precondition(missing.completion == true)
        print("OBSERVED After timeout the sheet returns success from the SDK without reconnecting")

        let failure = Sheet(success: false)
        failure.begin()
        failure.deviceManager.connectionStatePublisher.send(.connected)
        RunLoop.main.run(until: Date().addingTimeInterval(0.06))
        precondition(failure.completion == false)
        print("PASS A connected notification does not convert an SDK installation failure into success")
    }
}
"""

with tempfile.TemporaryDirectory(prefix="plaud-firmware-reconnect-") as dirname:
    tmp = Path(dirname)
    program = tmp / "Harness.swift"
    program.write_text(harness.replace("METHODS", methods))
    runner = tmp / "test"
    subprocess.run(["swiftc", "-parse-as-library", str(program), "-o", str(runner)], check=True)
    subprocess.run([str(runner)], check=True)
