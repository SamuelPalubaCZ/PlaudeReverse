"""Exercise firmware-offer presentation with simulated local versions and responses."""
from pathlib import Path
import subprocess
import sys
import tempfile

root = Path(sys.argv[1]).resolve()
sdk = root / "Plaud-AI/plaud-sdk-public"
bounce = root / "leo-6C656F/Bounce-App"
ios_source = (sdk / "ios/PlaudTemplateApp/Managers/DeviceManager.swift").read_text()
bounce_source = (bounce / "app/Bounce/Device/DeviceManager.swift").read_text()
android_source = (
    sdk / "android/app/src/main/java/com/plaud/template/managers/DeviceManager.kt"
).read_text()
classpath = ":".join(str(path) for path in sorted((root / "jars").glob("*.jar")))


def offer_block(source):
    start = source.index("        PlaudDeviceAgent.shared.checkFirmwareUpdate { [weak self] result in")
    end = source.index("\n        }", start) + len("\n        }")
    return source[start:end]


ios = offer_block(ios_source)
bounce_offer = offer_block(bounce_source)
mutate_start = bounce_source.index("    private func mutateDevice(")
mutate = bounce_source[mutate_start:bounce_source.index("\n}", mutate_start)]
swift = r"""
import Foundation

struct Offer {
    let hasUpdate: Bool
    let latestVersion: String
}
struct PlaudDevice {
    let id: String
    var firmwareVersion: String
    var latestFirmwareVersion: String? = nil
}
final class Subject {
    var value: PlaudDevice?
    func send(_ value: PlaudDevice) { self.value = value }
}
final class PlaudDeviceAgent {
    static let shared = PlaudDeviceAgent()
    var replies: [(Offer) -> Void] = []
    func checkFirmwareUpdate(_ handler: @escaping (Offer) -> Void) { replies.append(handler) }
    func deliver(_ offer: Offer) { replies.removeFirst()(offer) }
}
protocol TestClient: AnyObject {
    var display: Subject { get }
    func check()
}
final class PlaudSample: TestClient {
    let connectedDeviceSubject = Subject()
    var display: Subject { connectedDeviceSubject }
    func check() {
""" + ios + """
    }
}
final class Bounce: TestClient {
    let deviceSubject = Subject()
    var display: Subject { deviceSubject }
    func check() {
""" + bounce_offer + """
    }
""" + mutate + r"""
}

func processCallbacks() {
    RunLoop.main.run(until: Date().addingTimeInterval(0.02))
}
func check(_ client: TestClient, label: String) {
    let agent = PlaudDeviceAgent.shared
    client.display.send(PlaudDevice(id: "our-883", firmwareVersion: "V1.1.6"))
    client.check()
    agent.deliver(Offer(hasUpdate: false, latestVersion: ""))
    processCallbacks()
    precondition(client.display.value?.firmwareVersion == "V1.1.6")
    precondition(client.display.value?.latestFirmwareVersion == nil)
    client.check()
    agent.deliver(Offer(hasUpdate: true, latestVersion: "V1.3.0"))
    processCallbacks()
    precondition(client.display.value?.firmwareVersion == "V1.1.6")
    precondition(client.display.value?.latestFirmwareVersion == "V1.3.0")
    client.check()
    client.display.send(PlaudDevice(id: "second-recorder", firmwareVersion: "V1.5.0"))
    agent.deliver(Offer(hasUpdate: true, latestVersion: "V1.3.1"))
    processCallbacks()
    precondition(client.display.value?.id == "second-recorder")
    precondition(client.display.value?.firmwareVersion == "V1.5.0")
    precondition(client.display.value?.latestFirmwareVersion == "V1.3.1")
    print("PASS \(label): current version independent; late positive result can decorate another device")
}
check(PlaudSample(), label: "iOS sample")
check(Bounce(), label: "Bounce")
"""

lines = android_source.splitlines()
device_code = next(line for line in lines if "val deviceCode = rawVersion" in line).strip()
has_update = next(line for line in lines if "val hasUpdate = serverCode" in line).strip()
start = android_source.index("    private fun formatFirmwareVersion(")
end = android_source.index("\n    }", start) + len("\n    }")
android = android_source[start:end] + """
fun compare(rawVersion: String?, serverCode: Long, downloadUrl: String): Pair<Long, Boolean> {
""" + device_code + "\n" + has_update + """
    return deviceCode to hasUpdate
}
fun main() {
    check(formatFirmwareVersion("V65798") == "V1.1.6")
    check(formatFirmwareVersion("V1.1.6") == "V1.1.6")
    check(formatFirmwareVersion("T65798") == "T65798")
    check(compare("V65798", 65798, "present") == (65798L to false))
    check(compare("V65798", 65799, "present") == (65798L to true))
    check(compare("V65798", 65799, " ") == (65798L to false))
    println("PASS Android: update requires a greater numeric version and a nonblank download field")
    check(compare("V1.1.6", 65798, "present") == (0L to true))
    check(compare("T65798", 65798, "present") == (0L to true))
    check(compare(null, 65798, "present") == (0L to true))
    println("PASS Android: displayed semantic input, T prefix and absent value fall back to zero in comparison")
}
"""

with tempfile.TemporaryDirectory() as work:
    temp = Path(work)
    main = temp / "main.swift"
    main.write_text(swift)
    run = temp / "run"
    subprocess.run(["swiftc", str(main), "-o", str(run)], check=True)
    subprocess.run([str(run)], check=True)
    kotlin = temp / "Main.kt"
    kotlin.write_text(android)
    subprocess.run(
        ["java", "-cp", classpath, "org.jetbrains.kotlin.cli.jvm.K2JVMCompiler",
         "-no-stdlib", "-no-reflect", "-cp", classpath, str(kotlin), "-d", str(temp / "classes")],
        check=True,
    )
    subprocess.run(["java", "-cp", f"{temp / 'classes'}:{classpath}", "MainKt"], check=True)
