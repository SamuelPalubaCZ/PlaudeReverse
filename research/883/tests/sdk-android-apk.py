#!/usr/bin/env python3
"""Verify the ZIP layout and shared libraries in an Android SDK template build."""
import argparse
from collections import defaultdict
from hashlib import sha256
from pathlib import Path
import struct
from zipfile import ZipFile, ZIP_STORED

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("apk", type=Path)
parser.add_argument("aar", type=Path, help="AAR included by the template")
args = parser.parse_args()
print(f"APK SHA-256 {sha256(args.apk.read_bytes()).hexdigest()}")

per_abi = defaultdict(list)
sdk_libraries = 0
modified_libraries = []
with args.apk.open("rb") as binary, ZipFile(args.apk) as apk, ZipFile(args.aar) as aar:
    installed = {item.filename for item in apk.infolist()}
    inputs = {path for path in aar.namelist() if path.startswith("jni/") and path.endswith(".so")}
    for entry in apk.infolist():
        path = entry.filename
        if not path.startswith("lib/") or not path.endswith(".so"):
            continue
        _, abi, name = path.split("/")
        binary.seek(entry.header_offset)
        header = binary.read(30)
        if len(header) != 30 or header[:4] != b"PK\x03\x04":
            raise ValueError(f"{path}: invalid local ZIP header")
        name_length, extra_length = struct.unpack_from("<HH", header, 26)
        offset = entry.header_offset + 30 + name_length + extra_length
        per_abi[abi].append((name, offset, entry.compress_type == ZIP_STORED))
        source = f"jni/{abi}/{name}"
        if source in inputs:
            sdk_libraries += 1
            if apk.read(entry) != aar.read(source):
                modified_libraries.append(path)
    absent = sorted(path.replace("jni/", "lib/", 1) for path in inputs
                    if path.replace("jni/", "lib/", 1) not in installed)

for abi, items in sorted(per_abi.items()):
    uncompressed = [item for item in items if item[2]]
    aligned_4k = sum(offset % 4096 == 0 for _, offset, _ in uncompressed)
    aligned_16k = sum(offset % 16384 == 0 for _, offset, _ in uncompressed)
    print(f"{abi}: {len(items)} libraries; stored {len(uncompressed)}; "
          f"4 KiB aligned {aligned_4k}; 16 KiB aligned {aligned_16k}")
print(f"AAR native libraries found in APK: {sdk_libraries}/{len(inputs)}")
print("Present AAR native libraries with changed bytes:", ", ".join(sorted(modified_libraries)) or "none")
print("Missing AAR native libraries:", ", ".join(absent) or "none")
