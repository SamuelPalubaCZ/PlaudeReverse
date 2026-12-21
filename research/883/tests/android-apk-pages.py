"""Inspect native library alignment in a built Android APK."""
import hashlib
import struct
import sys
import zipfile
from pathlib import Path

PAGE_SIZE = 16384


def load_segments(library):
    if library[:4] != b"\x7fELF" or library[5] != 1:
        raise ValueError("Expected a little-endian ELF library")
    if library[4] == 2:
        offset = struct.unpack_from("<Q", library, 32)[0]
        entry_size, count = struct.unpack_from("<HH", library, 54)
        for index in range(count):
            kind, _, file_offset, address, _, _, _, alignment = struct.unpack_from(
                "<IIQQQQQQ", library, offset + index * entry_size
            )
            if kind == 1:
                yield file_offset, address, alignment
    elif library[4] == 1:
        offset = struct.unpack_from("<I", library, 28)[0]
        entry_size, count = struct.unpack_from("<HH", library, 42)
        for index in range(count):
            kind, file_offset, address, _, _, _, _, alignment = struct.unpack_from(
                "<IIIIIIII", library, offset + index * entry_size
            )
            if kind == 1:
                yield file_offset, address, alignment
    else:
        raise ValueError("Unknown ELF class")


def zip_payload_offset(apk_file, entry):
    apk_file.seek(entry.header_offset)
    header = apk_file.read(30)
    if header[:4] != b"PK\x03\x04":
        raise ValueError(f"Missing ZIP local header for {entry.filename}")
    name_size, extra_size = struct.unpack_from("<HH", header, 26)
    return entry.header_offset + len(header) + name_size + extra_size


def inspect(path):
    with path.open("rb") as apk_file, zipfile.ZipFile(path) as apk:
        digest = hashlib.file_digest(apk_file, "sha256").hexdigest()
        print(f"{path.name} sha256={digest}")
        print("library min_LOAD_align LOAD_16KiB ZIP_method ZIP_payload_offset ZIP_16KiB")
        for entry in sorted(apk.infolist(), key=lambda item: item.filename):
            if not (entry.filename.startswith("lib/") and entry.filename.endswith(".so")):
                continue
            segments = list(load_segments(apk.read(entry)))
            min_alignment = min(alignment for _, _, alignment in segments)
            elf_aligned = all(
                alignment >= PAGE_SIZE and (file_offset - address) % PAGE_SIZE == 0
                for file_offset, address, alignment in segments
            )
            payload = zip_payload_offset(apk_file, entry)
            if entry.compress_type == zipfile.ZIP_STORED:
                method = "stored"
                zip_aligned = "yes" if payload % PAGE_SIZE == 0 else "no"
            else:
                method = f"compressed({entry.compress_type})"
                zip_aligned = "n/a"
            print(
                f"{entry.filename} {min_alignment} {'yes' if elf_aligned else 'no'} "
                f"{method} {payload} {zip_aligned}"
            )


if __name__ == "__main__":
    for argument in sys.argv[1:]:
        inspect(Path(argument))
