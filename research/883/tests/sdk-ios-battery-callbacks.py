#!/usr/bin/env python3
"""Verify iOS battery callbacks under synthetic event ordering, without BLE."""
from pathlib import Path
import subprocess
import sys
import tempfile

sdk, bounce = map(Path, sys.argv[1:])
template = (sdk / "ios/PlaudTemplateApp/Managers/DeviceManager.swift").read_text()
bounce_source = (bounce / "app/Bounce/Device/DeviceManager.swift").read_text()


def method(source, name):
    start = source.index(f"    func {name}(")
    end = source.index("\n    }", start)
    return source[start:end + len("\n    }")]


code = r"""
import Foundation
struct PlaudDevice {
    let serial: String
    var batteryLevel: Int
    var isCharging = false
}
final class Subject {
    var value: PlaudDevice?
    func send(_ value: PlaudDevice?) { self.value = value }
}
protocol Client {
    var current: Subject { get }
    func blePowerChange(power: Int, oldPower: Int)
    func bleChargingState(isCharging: Bool, level: Int)
}
final class Template: Client {
    let connectedDeviceSubject = Subject()
    var current: Subject { connectedDeviceSubject }
    TEMPLATE
}
final class Bounce: Client {
    let deviceSubject = Subject()
    var current: Subject { deviceSubject }
    BOUNCE
}

func drainMainQueue() {
    var completed = false
    DispatchQueue.main.async { completed = true }
    while !completed {
        RunLoop.current.run(until: Date().addingTimeInterval(0.002))
    }
}

for (label, client) in [("iOS template", Template() as Client), ("Bounce", Bounce() as Client)] {
    client.current.value = PlaudDevice(serial: "A", batteryLevel: 82)
    client.bleChargingState(isCharging: true, level: 79)
    client.blePowerChange(power: 80, oldPower: 82)
    drainMainQueue()
    precondition(client.current.value?.batteryLevel == 80 && client.current.value?.isCharging == true)
    print("PASS \(label): battery events replace the level; a power-only event preserves charging status")

    client.bleChargingState(isCharging: true, level: 18)
    client.current.value = PlaudDevice(serial: "B", batteryLevel: 88)
    drainMainQueue()
    precondition(client.current.value?.serial == "B" && client.current.value?.batteryLevel == 18)
    print("OBSERVED \(label): a queued update is applied to the newly selected device in the fixture")
}
"""

template_callbacks = "\n".join(method(template, name) for name in ("blePowerChange", "bleChargingState"))
mutate_start = bounce_source.index("    private func mutateDevice(")
mutate_end = bounce_source.index("\n    }", mutate_start) + len("\n    }")
bounce_callbacks = "\n".join(
    [bounce_source[mutate_start:mutate_end], *(method(bounce_source, name) for name in ("blePowerChange", "bleChargingState"))]
)
with tempfile.TemporaryDirectory(prefix="plaud-ios-battery-callbacks-") as work:
    program = Path(work) / "main.swift"
    program.write_text(code.replace("TEMPLATE", template_callbacks).replace("BOUNCE", bounce_callbacks))
    subprocess.run(["swift", str(program)], check=True)
