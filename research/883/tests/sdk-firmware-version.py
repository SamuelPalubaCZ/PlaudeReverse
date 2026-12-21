"""Run with the path to the pinned plaud-sdk-public source tree."""
from pathlib import Path
import subprocess
import sys
import tempfile

sdk = Path(sys.argv[1])
relative_path = "ios/PlaudTemplateApp/Managers/DeviceManager.swift"
source = (sdk / relative_path).read_text()
start = source.index("    private func formatFirmwareVersion(")
second = source.index("    private func formatVersionCode(", start)
end = source.index("\n    }", second) + len("\n    }")

harness = '''
import Foundation

struct BleDevice {
    let versionTypeStr: String
    let versionCode: Int
}

struct Harness {
''' + source[start:end] + '''

    func verify(_ code: Int, _ type: String, _ expected: String) {
        let version = formatFirmwareVersion(BleDevice(versionTypeStr: type, versionCode: code))
        precondition(version == expected)
        print(String(format: "0x%06X", code) + " / " + type + " -> " + version)
    }
}

let harness = Harness()
harness.verify(0x010106, "V", "V1.1.6")
harness.verify(0x010600, "V", "V1.6.0")
harness.verify(0x010700, "V", "V1.7.0")
harness.verify(0x010106, "T", "T1.1.6")
harness.verify(0x010106, "G", "G1.1.6")
harness.verify(0x010106, "", "1.1.6")
harness.verify(116, "V", "V0116")
harness.verify(0, "V", "Vunknown")
'''

print(f"Zdroj: {relative_path}", flush=True)
print("Očekávaná revize: bdd0f1fe74547b8bb5ea1ff88e8ea3faab06a405", flush=True)
print("Izolované funkce formátování, bez rekordéru a bez sítě.", flush=True)
with tempfile.TemporaryDirectory() as folder:
    swift_file = Path(folder) / "main.swift"
    swift_file.write_text(harness)
    subprocess.run(["swift", str(swift_file)], check=True)
