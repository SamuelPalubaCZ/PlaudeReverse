"""Summarize a local ZIP archive without printing filenames."""
import argparse
from collections import Counter
import json
from pathlib import Path, PurePosixPath
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unicodedata
import zipfile


TEXT_EXTENSIONS = {".txt", ".srt", ".vtt", ".md", ".docx", ".pdf", ".html"}
MEDIA_EXTENSIONS = {
    ".mp3", ".wav", ".ogg", ".opus", ".flac", ".m4a", ".aac", ".mp4",
    ".webm", ".aiff", ".asr",
}
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".heic", ".webp", ".gif"}
DATA_EXTENSIONS = {".csv", ".json", ".jsonl", ".xml"}
APPLEDOUBLE_MAGIC = b"\x00\x05\x16\x07"


def group(member):
    suffix = PurePosixPath(member.filename).suffix.lower()
    if suffix in MEDIA_EXTENSIONS:
        return "media_candidates"
    if suffix in TEXT_EXTENSIONS:
        return "text_candidates"
    if suffix in IMAGE_EXTENSIONS:
        return "image_candidates"
    if suffix in DATA_EXTENSIONS:
        return "structured_data_candidates"
    return "other_files"


def repeated_names(names):
    normalized = (unicodedata.normalize("NFC", name).casefold() for name in names)
    return sum(count - 1 for count in Counter(normalized).values())


def check_crc(archive, members):
    # Use the entry object so duplicate paths are each verified independently.
    try:
        for member in members:
            with archive.open(member) as stream:
                while stream.read(1024 * 1024):
                    pass
    except zipfile.BadZipFile:
        return "failed"
    return "passed"


def check_audio_members(archive, members):
    from check_audio import AUDIO_SUFFIXES, inspect as inspect_audio

    counts = dict(decoded=0, empty=0, unreadable=0, decode_failed=0, unsupported=0,
                  appledouble_sidecars=0)
    for member in members:
        member_path = PurePosixPath(member.filename)
        suffix = member_path.suffix.lower()
        is_macos_companion = member.filename.startswith("__MACOSX/") and member_path.name.startswith("._")
        if is_macos_companion:
            try:
                with archive.open(member) as source:
                    if source.read(len(APPLEDOUBLE_MAGIC)) == APPLEDOUBLE_MAGIC:
                        counts["appledouble_sidecars"] += 1
                        continue
            except (zipfile.BadZipFile, RuntimeError, NotImplementedError):
                counts["unreadable"] += 1
                continue
        if suffix not in AUDIO_SUFFIXES:
            counts["unsupported"] += 1
            continue
        if member.file_size == 0:
            counts["empty"] += 1
            continue
        with TemporaryDirectory(prefix="plaud-audio-check-") as directory:
            local = Path(directory) / f"audio{suffix}"
            try:
                # The member's archive path is never used as a filesystem path.
                with archive.open(member) as source, local.open("wb") as target:
                    shutil.copyfileobj(source, target, 1024 * 1024)
            except (zipfile.BadZipFile, RuntimeError, NotImplementedError):
                counts["unreadable"] += 1
                continue
            try:
                inspect_audio(local)
            except (ValueError, KeyError, subprocess.CalledProcessError):
                counts["decode_failed"] += 1
            else:
                counts["decoded"] += 1
    return counts


def inspect(path, verify=False, verify_audio=False):
    with zipfile.ZipFile(path, "r") as archive:
        members = [member for member in archive.infolist() if not member.is_dir()]
        groups = Counter(group(member) for member in members)
        result = {
            "files": len(members),
            "by_filename_extension": dict(sorted(groups.items())),
            "uncompressed_bytes_declared": sum(member.file_size for member in members),
            "files_in_subdirectories": sum("/" in member.filename for member in members),
            "repeated_paths_ignoring_case_and_unicode_normalization": repeated_names(
                member.filename for member in members
            ),
            "repeated_leaf_names_ignoring_case_and_unicode_normalization": repeated_names(
                PurePosixPath(member.filename).name for member in members
            ),
            "zip_crc": "unchecked",
        }
        if verify:
            result["zip_crc"] = check_crc(archive, members)
        if verify_audio:
            result["audio_validation"] = check_audio_members(
                archive, (member for member in members if group(member) == "media_candidates"),
            )
        return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--verify", action="store_true", help="Read the full ZIP to check its CRCs.")
    parser.add_argument("--verify-audio", action="store_true",
                        help="Decode supported media one at a time using a temporary local file.")
    args = parser.parse_args()
    if args.verify_audio and not all(shutil.which(executable) for executable in ("ffmpeg", "ffprobe")):
        parser.exit(1, "Audio verification requires ffmpeg and ffprobe.\n")
    try:
        result = inspect(args.archive, args.verify, args.verify_audio)
    except (OSError, zipfile.BadZipFile, RuntimeError, NotImplementedError):
        parser.exit(1, "The ZIP could not be opened or read.\n")
    print(json.dumps(result, indent=2))
    audio = result.get("audio_validation", {})
    return int(result["zip_crc"] == "failed" or any(
        audio.get(status) for status in ("empty", "unreadable", "decode_failed")
    ))


if __name__ == "__main__":
    raise SystemExit(main())
