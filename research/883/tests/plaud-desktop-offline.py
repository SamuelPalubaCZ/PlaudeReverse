#!/usr/bin/env python3
"""Read Plaud Desktop's bundled diagnostic filter and exercise its URL decisions."""
import argparse
import json
from pathlib import Path
import plistlib
import struct
import subprocess

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("app", type=Path)
args = parser.parse_args()
contents = args.app / "Contents"
info = plistlib.loads((contents / "Info.plist").read_bytes())

with (contents / "Resources/app.asar").open("rb") as archive:
    _, header_size, _, json_size = struct.unpack("<4I", archive.read(16))
    tree = json.loads(archive.read(json_size))

    def entry(path):
        location = tree
        for part in path.split("/"):
            location = location["files"][part]
        return location

    def read(path):
        location = entry(path)
        archive.seek(8 + header_size + int(location["offset"]))
        return archive.read(location["size"]).decode()

    def scripts(location, prefix):
        for name, value in location.get("files", {}).items():
            path = prefix + name
            if "files" in value:
                yield from scripts(value, path + "/")
            elif name.endswith(".js") and "offset" in value:
                yield path

    indicators = (
        "navigator.bluetooth", "requestLEScan", "select-bluetooth-device",
        "select-usb-device", "navigator.usb", "navigator.serial", "CoreBluetooth",
        "getUserMedia",
    )
    counts = dict.fromkeys(indicators, 0)
    for path in scripts(entry("out"), "out/"):
        source = read(path)
        for indicator in indicators:
            counts[indicator] += source.count(indicator)

    chunks_path = "out/main/chunks"
    diagnostic_name = next(name for name in entry(chunks_path)["files"]
                           if name.startswith("simulateOfflineService-"))
    diagnostic = read(f"{chunks_path}/{diagnostic_name}")
    network_name = next(name for name in entry(chunks_path)["files"]
                        if name.startswith("network-"))
    network = read(f"{chunks_path}/{network_name}")
    assert '"simulateOffline"' in network and '? "offline" : status' in network
    assert "electron.session.defaultSession" in diagnostic
    assert "getApiSessionWebRequest()" in diagnostic and "subscribeApiSessionCreated" in diagnostic
    assert "reloadPrimaryWindow()" in diagnostic

    start = diagnostic.index("const BLOCKED_URL_PATTERNS")
    end = diagnostic.index("let unsubscribeApiSessionCreated", start)
    filter_code = diagnostic[start:end]

print(f"App build: {info['CFBundleVersion']}")
print(f"Bundled diagnostic module: {diagnostic_name}")
print(f"Bluetooth purpose description present: {'NSBluetoothAlwaysUsageDescription' in info}")
print(f"Packaged application JavaScript indicators: {json.dumps(counts)}")
print("PASS Diagnostic source covers the default Chromium session and the API sessions")
harness = """
const assert = require("node:assert/strict");
const async = { tryit: (fn) => () => {
    try { return [null, fn()]; } catch (error) { return [error]; }
}};
FILTER_CODE
assert.deepEqual(BLOCKED_URL_PATTERNS, ["http://*/*", "https://*/*", "ws://*/*", "wss://*/*"]);
const run = makeBlockListener();
const blocks = (url) => {
    let result;
    run({ url }, (next) => result = next.cancel);
    return result;
};
for (const url of ["https://example.test/a", "wss://example.test/b"]) {
    assert.equal(blocks(url), true);
}
console.log("PASS Synthetic external HTTPS and WSS requests are blocked");
for (const url of ["http://localhost/a", "http://127.0.0.1/a", "http://[::1]/a"]) {
    assert.equal(blocks(url), false);
}
console.log("PASS Synthetic loopback requests are allowed");
"""
subprocess.run(["node", "-e", harness.replace("FILTER_CODE", filter_code)], check=True)
