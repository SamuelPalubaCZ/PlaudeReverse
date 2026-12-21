#!/usr/bin/env python3
"""Compare target APIs and 16 KiB native library layout in local Android APKs."""
import argparse
from hashlib import file_digest
from pathlib import Path
import re
import struct
import subprocess
import tempfile
from zipfile import ZIP_STORED, ZipFile

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("apks", nargs="+", type=Path)
args = parser.parse_args()
page_size = 16 * 1024

with tempfile.TemporaryDirectory(prefix="plaud-apk-alignment-") as work:
    library = Path(work) / "library.so"
    for path in args.apks:
        print(path.name)
        for field in ("application-id", "version-name", "version-code", "min-sdk", "target-sdk"):
            value = subprocess.check_output(
                ["apkanalyzer", "manifest", field, str(path)], text=True,
            ).strip()
            print(f"  {field}: {value}")
        with path.open("rb") as stream:
            print(f"  SHA-256: {file_digest(stream, 'sha256').hexdigest()}")
        with path.open("rb") as stream, ZipFile(path) as apk:
            for abi in ("arm64-v8a", "x86_64"):
                entries = [item for item in apk.infolist()
                           if item.filename.startswith(f"lib/{abi}/") and item.filename.endswith(".so")]
                under_aligned = []
                unaligned_zip = []
                stored_count = 0
                for item in entries:
                    library.write_bytes(apk.read(item))
                    output = subprocess.check_output(
                        ["xcrun", "llvm-objdump", "-p", str(library)], text=True,
                    )
                    powers = re.findall(r"^\s*LOAD\s+.*?align 2\*\*(\d+)", output, re.M)
                    if not powers:
                        raise ValueError(f"{item.filename}: no ELF LOAD segments found")
                    minimum = 1 << min(map(int, powers))
                    name = Path(item.filename).name
                    if minimum < page_size:
                        under_aligned.append(f"{name} ({minimum})")
                    if item.compress_type == ZIP_STORED:
                        stored_count += 1
                        stream.seek(item.header_offset + 26)
                        name_length, extra_length = struct.unpack("<HH", stream.read(4))
                        data_offset = item.header_offset + 30 + name_length + extra_length
                        if data_offset % page_size:
                            unaligned_zip.append(name)
                print(f"  {abi}: {len(entries)} libraries, {stored_count} ZIP stored")
                print(f"    ELF LOAD alignment below 16384: {', '.join(under_aligned) or 'none'}")
                print(f"    Unaligned ZIP offsets for stored entries: {', '.join(unaligned_zip) or 'none'}")
