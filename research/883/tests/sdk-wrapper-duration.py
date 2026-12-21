#!/usr/bin/env python3
"""Compare the iOS file-list bridges and the SDK's Android duration calculator."""
import argparse
from pathlib import Path
import subprocess
import tempfile
import zipfile

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("wrappers", type=Path, help="directory with the three Plaud wrapper checkouts")
parser.add_argument("sdk_aar", type=Path)
parser.add_argument("android_jar", type=Path)
parser.add_argument("kotlin_stdlib", type=Path)
args = parser.parse_args()
wrappers = {
    "Flutter": "embedded-flutter/plugins/plaud_sdk/ios/Classes/PlaudSdkPlugin.swift",
    "ReactNative": "embedded-react-native/modules/plaud-sdk/ios/PlaudSdkModule.swift",
    "Capacitor": "embedded-capacitor/ios/PlaudPlugin/Sources/PlaudPlugin/PlaudSdkPlugin.swift",
}
swift = """
struct BleFile {
    let sn = "synthetic"
    let sessionId = 42
    let size = 10_000
    let scenes = 0
    let channels = 2
    let isOgg = false
    let isMusic = false
    func duration() -> Int { 2500 } // milliseconds, per the included SDK header
}
func observe(_ event: String, _ payload: [String: Any]) {
    guard event == "fileList", let files = payload["files"] as? [[String: Any]],
          let item = files.first else { fatalError("Missing file-list payload") }
    precondition(item["channels"] as? Int == 2)
    precondition(item["duration"] as? Int == 2500)
    print("PASS iOS bridge passes 2500 through unchanged for 2500 ms and preserves the per-file channel count")
}
"""
for name, path in wrappers.items():
    source = (args.wrappers / path).read_text()
    start = source.index("func bleFileList(bleFiles: [BleFile])")
    end = source.index("\n    }" if name == "Capacitor" else "\n  }", start)
    swift += f"""
struct {name} {{
    func emit(_ event: String, _ payload: [String: Any]) {{ observe(event, payload) }}
    func notify(_ event: String, _ payload: [String: Any]) {{ observe(event, payload) }}
    {source[start:end]}
    }}
}}
print("{name}", terminator: ": ")
{name}().bleFileList(bleFiles: [BleFile()])
"""

java = """
import com.tinnotech.penblesdk.entity.BleFile;
public class Probe {
    static long check(long bytes, int channels, long expectedMillis) {
        long millis = BleFile.calculateOpusDuration(bytes, channels);
        if (millis != expectedMillis) throw new AssertionError(millis);
        return millis / 1000;
    }
    public static void main(String[] args) {
        if (check(10000, 1, 2500) != 2 || check(10000, 2, 1240) != 1)
            throw new AssertionError("Unexpected whole-second values");
        if (check(6000, 2, 740) != 0) throw new AssertionError("Expected truncation");
        check(10185, 1, 2540);
        System.out.println("PASS Android SDK maps 10000 bytes to 2500 ms at 1 channel and 1240 ms at 2 channels");
        System.out.println("PASS Whole-second bridge conversion maps 2500 / 1240 / 740 ms to 2 / 1 / 0 s");
        System.out.println("PASS Counting 185 additional bytes as audio changes the mono estimate from 2500 to 2540 ms");
    }
}
"""

with tempfile.TemporaryDirectory(prefix="plaud-wrapper-duration-") as directory:
    path = Path(directory)
    source = path / "Main.swift"
    source.write_text(swift)
    runner = path / "swift-check"
    subprocess.run(["swiftc", str(source), "-o", str(runner)], check=True)
    subprocess.run([str(runner)], check=True)

    classes = path / "classes.jar"
    with zipfile.ZipFile(args.sdk_aar) as aar:
        classes.write_bytes(aar.read("classes.jar"))
    source = path / "Probe.java"
    source.write_text(java)
    classpath = ":".join(map(str, (path, classes, args.android_jar, args.kotlin_stdlib)))
    subprocess.run(["javac", "-cp", classpath, "-d", str(path), str(source)], check=True)
    subprocess.run(["java", "-cp", classpath, "Probe"], check=True)
