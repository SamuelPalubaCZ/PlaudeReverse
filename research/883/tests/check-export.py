"""Exercise the local export audit with synthetic ZIP fixtures."""
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import warnings
import wave
import zipfile

script = Path(__file__).resolve().parents[1] / "check_export.py"
spec = importlib.util.spec_from_file_location("check_export", script)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)

with tempfile.TemporaryDirectory() as work:
    archive = Path(work) / "fixture.zip"
    payload = b"unique dummy audio bytes"
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_STORED) as output:
        output.writestr("a/", "")
        output.writestr("a/One.wav", payload)
        output.writestr("b/one.WAV", b"second mock audio")
        output.writestr("a/ONE.WAV", b"collision")
        output.writestr("one.srt", b"dummy subtitle")
        output.writestr("map.json", b"{}")
        output.writestr("picture.png", b"dummy image")
    headers = module.inspect(archive)
    assert headers["files"] == 6 and headers["files_in_subdirectories"] == 3
    assert headers["by_filename_extension"] == {
        "image_candidates": 1, "media_candidates": 3,
        "structured_data_candidates": 1, "text_candidates": 1,
    }
    assert headers["repeated_paths_ignoring_case_and_unicode_normalization"] == 1
    assert headers["repeated_leaf_names_ignoring_case_and_unicode_normalization"] == 2
    assert headers["zip_crc"] == "unchecked"
    assert module.inspect(archive, verify=True)["zip_crc"] == "passed"
    assert module.repeated_names(["Café", "CAFE\u0301"]) == 1
    print("PASS: counts ZIP entries, including same-name recordings, without extracting data")
    print("PASS: reports case and Unicode normalization collisions")
    print("PASS: full CRC verification of the synthetic archive")
    data = archive.read_bytes()
    assert data.count(payload) == 1
    archive.write_bytes(data.replace(payload, b"x" * len(payload)))
    assert module.inspect(archive)["zip_crc"] == "unchecked"
    assert module.inspect(archive, verify=True)["zip_crc"] == "failed"
    print("PASS: altered member passes inventory but fails the CRC check")
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_STORED) as output:
        output.writestr("same.wav", payload)
        with warnings.catch_warnings():
            warnings.filterwarnings("ignore", message="Duplicate name:")
            output.writestr("same.wav", b"last entry")
    data = archive.read_bytes()
    archive.write_bytes(data.replace(payload, b"x" * len(payload)))
    assert module.inspect(archive, verify=True)["zip_crc"] == "failed"
    print("PASS: corruption in the first of two exact-name duplicates also fails verification")

    def audit_audio(expected_status):
        run = subprocess.run([sys.executable, str(script), "--verify-audio", str(archive)],
                             check=False, capture_output=True, text=True)
        assert run.returncode == expected_status, run.stderr
        assert all(name not in run.stdout for name in ("fixture.zip", "private", "broken.wav"))
        return json.loads(run.stdout)["audio_validation"]

    assert audit_audio(1) == dict(decoded=0, empty=0, unreadable=1, decode_failed=1, unsupported=0,
                                  appledouble_sidecars=0)
    print("PASS: audio verification reads both duplicate members and separates CRC failure from decoding failure")

    data = io.BytesIO()
    with wave.open(data, "wb") as wav:
        wav.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        wav.writeframes(b"\x00\x01" * 1600)
    with zipfile.ZipFile(archive, "w") as output:
        output.writestr("a/private.wav", data.getvalue())
        output.writestr("b/private.wav", b"")
        output.writestr("c/broken.wav", b"plain text")
        output.writestr("recording.aiff", b"not audited")
        output.writestr("private.json", "{}")
    assert audit_audio(1) == dict(decoded=1, empty=1, unreadable=0, decode_failed=1, unsupported=1,
                                  appledouble_sidecars=0)
    print("PASS: playable, empty, invalid and unsupported media are counted separately without revealing names")

    with zipfile.ZipFile(archive, "w") as output:
        output.writestr("only-transcript.vtt", "WEBVTT")
    assert audit_audio(0) == dict(decoded=0, empty=0, unreadable=0, decode_failed=0, unsupported=0,
                                  appledouble_sidecars=0)
    print("PASS: a text-only archive reports zero decoded audio files")

    with zipfile.ZipFile(archive, "w") as output:
        output.writestr("a/private.wav", data.getvalue())
        output.writestr("__MACOSX/a/._private.wav", b"\x00\x05\x16\x07" + bytes(40))
        output.writestr("__MACOSX/a/._other.wav", data.getvalue())
    assert audit_audio(0) == dict(decoded=2, empty=0, unreadable=0, decode_failed=0, unsupported=0,
                                  appledouble_sidecars=1)
    assert module.inspect(archive, verify=True)["zip_crc"] == "passed"
    print("PASS: confirmed AppleDouble metadata is counted separately and a valid similarly named WAV decodes")
    print("Synthetic archive only; no Plaud metadata, account, recordings or device used.")
