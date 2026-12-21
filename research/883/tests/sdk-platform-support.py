#!/usr/bin/env python3
"""Check binary platform metadata and link a minimal program without executing SDK code."""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from pathlib import Path
import plistlib
import re
import subprocess
import tempfile
from urllib.request import urlopen
from zipfile import ZipFile

frameworks = ("PlaudBleSDK", "PlaudDeviceBasicSDK", "PlaudWiFiSDK")
sources = {
    "native": ("plaud-sdk-public", "bdd0f1fe74547b8bb5ea1ff88e8ea3faab06a405",
               "sdk/android/plaud-sdk.aar", "sdk/ios"),
    "Flutter": ("embedded-flutter", "6b464003d3691b5e1292ea314d362a4bfaf69e23",
                "plugins/plaud_sdk/android/m2repo/ai/plaud/sdk/plaud-sdk/1.0.0/plaud-sdk-1.0.0.aar",
                "plugins/plaud_sdk/ios/Frameworks"),
    "React Native": ("embedded-react-native", "42d6e9248e75eb79d6d1ad60f6581aaf8f001430",
                     "modules/plaud-sdk/android/libs/plaud-sdk.aar", "modules/plaud-sdk/ios/Frameworks"),
    "Capacitor": ("embedded-capacitor", "2a1c899602ac073eb00cae46a8e96c4ebcd6bc0d",
                  "android/app/libs/plaud-sdk.aar", "ios/PlaudPlugin/Frameworks"),
}

def download(repo, commit, file, target):
    url = f"https://raw.githubusercontent.com/Plaud-AI/{repo}/{commit}/{file}"
    target.parent.mkdir(parents=True, exist_ok=True)
    with urlopen(url, timeout=30) as response:
        target.write_bytes(response.read())

def command(*args):
    return subprocess.check_output(args, text=True, stderr=subprocess.STDOUT).strip()

with tempfile.TemporaryDirectory(prefix="plaud-platform-support-") as dirname:
    tmp = Path(dirname)
    with ThreadPoolExecutor(max_workers=8) as pool:
        downloads = []
        for label, (repo, commit, aar, ios) in sources.items():
            downloads.append(pool.submit(download, repo, commit, aar, tmp / label / "sdk.aar"))
            for framework in frameworks:
                if label == "native":
                    path = f"{ios}/{framework}.framework/{framework}"
                    local = tmp / label / f"{framework}.framework" / framework
                else:
                    path = f"{ios}/{framework}.xcframework/Info.plist"
                    local = tmp / label / f"{framework}.plist"
                downloads.append(pool.submit(download, repo, commit, path, local))
        for work in downloads:
            work.result()

    native = tmp / "native"
    for framework in frameworks:
        binary = native / f"{framework}.framework" / framework
        platforms = set(re.findall(r"^\s*platform\s+(\S+)", command("xcrun", "otool", "-l", str(binary)), re.M))
        minimum = set(re.findall(r"^\s*minos\s+(\S+)", command("xcrun", "otool", "-l", str(binary)), re.M))
        print(f"iOS {framework}: {command('xcrun', 'lipo', '-archs', str(binary))}; "
              f"Mach-O platform {', '.join(sorted(platforms))}; minimum {', '.join(sorted(minimum))}")

    for label in ("Flutter", "React Native", "Capacitor"):
        print(f"{label} XCFramework entries:")
        for framework in frameworks:
            with (tmp / label / f"{framework}.plist").open("rb") as f:
                entries = plistlib.load(f)["AvailableLibraries"]
            targets = [
                " ".join((item["SupportedPlatform"], item.get("SupportedPlatformVariant", "device"),
                          ",".join(item["SupportedArchitectures"])))
                for item in entries
            ]
            print(f"  {framework}: {', '.join(targets)}")

    main = tmp / "main.c"
    main.write_text("int main(void) { return 0; }\n")
    for sdk, triple, want in (
        ("iphoneos", "arm64-apple-ios14.0", None),
        ("iphonesimulator", "arm64-apple-ios14.0-simulator", "iOS-simulator"),
        ("macosx", "arm64-apple-macos14.0", "macOS"),
        ("macosx", "arm64-apple-ios14.0-macabi", "macCatalyst"),
    ):
        result = subprocess.run(
            ["xcrun", "--sdk", sdk, "clang", "-target", triple, "-isysroot",
             command("xcrun", "--sdk", sdk, "--show-sdk-path"), "-F", str(native),
             "-framework", "PlaudBleSDK", str(main), "-o", str(tmp / "test")],
            capture_output=True, text=True,
        )
        if want:
            assert result.returncode and f"building for '{want}'" in result.stderr, result.stderr
            assert "built for 'iOS'" in result.stderr, result.stderr
            print(f"link {triple}: rejected platform mismatch")
        else:
            assert result.returncode == 0, result.stderr
            print(f"link {triple}: success")

    seen = set()
    for label in sources:
        aar = tmp / label / "sdk.aar"
        digest = sha256(aar.read_bytes()).hexdigest()
        print(f"Android {label}: SHA-256 {digest}")
        if digest in seen:
            continue
        seen.add(digest)
        with ZipFile(aar) as archive:
            for entry in sorted(archive.namelist()):
                if not entry.startswith("jni/") or not entry.endswith(".so"):
                    continue
                binary = tmp / "library.so"
                binary.write_bytes(archive.read(entry))
                output = command("xcrun", "llvm-objdump", "-p", str(binary))
                alignments = re.findall(r"^\s*LOAD\s+.*?align 2\*\*(\d+)", output, re.M)
                if not alignments:
                    raise ValueError(f"{entry}: no LOAD segment alignment")
                print(f"  {entry}: minimum LOAD alignment {2 ** min(map(int, alignments))}")
