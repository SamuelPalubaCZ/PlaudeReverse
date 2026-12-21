"""Run OpenPlod's actual HTTP import and audio routes with a temporary local vault."""
from contextlib import contextmanager
import argparse
from datetime import datetime, timezone
import errno
import hashlib
import json
from pathlib import Path
import secrets
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import time
import uuid
from urllib.error import HTTPError, URLError
from urllib.request import ProxyHandler, Request, build_opener

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("repo", type=Path)
parser.add_argument("--browser", type=Path, help="Chromium executable for the web player check")
scenario = parser.add_mutually_exclusive_group()
scenario.add_argument("--resumable", action="store_true", help="Exercise the mobile upload before local playback")
scenario.add_argument("--metadata", action="store_true", help="Compare embedded and explicit capture dates")
scenario.add_argument("--replace", action="store_true", help="Check replacement, stale metadata and re-import")
scenario.add_argument("--markers", action="store_true", help="Check RIFF cue points on import and playback")
scenario.add_argument("--web-formats", action="store_true", help="Play and export WAV, MP3 and Ogg via WebKit")
parser.add_argument("--server", type=Path, help="Use the packaged OpenPlod server instead of building from source")
options = parser.parse_args()
repo = options.repo.resolve()
profile = '(version 1)(allow default)(deny network-outbound)(allow network-outbound (remote ip "localhost:*"))'
sandbox = ["/usr/bin/sandbox-exec", "-p", profile]
opener = build_opener(ProxyHandler({}))
token = secrets.token_urlsafe(24)
bun = shutil.which("bun")
assert bun, "Bun is required"


def request(base, route, *, method="GET", headers=None, data=None):
    req = Request(base + route, method=method, data=data, headers={
        "X-OpenPlod-Token": token, **(headers or {}),
    })
    try:
        response = opener.open(req, timeout=1)
    except HTTPError as error:
        response = error
    with response:
        return response.status, response.headers, response.read()


@contextmanager
def vault(root):
    with socket.socket() as candidates:
        candidates.bind(("127.0.0.1", 0))
        port = candidates.getsockname()[1]
    base = f"http://127.0.0.1:{port}"
    env = {
        "PATH": f"{Path(bun).parent}:/opt/homebrew/bin:/usr/bin:/bin",
        "DATABASE_URL": str(root / "catalog.sqlite"),
        "OPENPLOD_LIBRARY_PATH": str(root / "recordings"),
        "OPENPLOD_API_TOKEN": token,
        "HOST": "127.0.0.1",
        "PORT": str(port),
    }
    if options.metadata:
        env["PLAUD_SYNC_PATH"] = str(root / "incoming")
    log = root / "backend.log"
    if options.server:
        command = [str(options.server.resolve())]
        cwd = root
    else:
        command = [bun, "--no-env-file", "src/index.ts"]
        cwd = repo
    with log.open("ab") as output:
        server = subprocess.Popen([*sandbox, *command], cwd=cwd, env=env,
                                  stdout=output, stderr=output)
        try:
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline and server.poll() is None:
                try:
                    code, _, data = request(base, "/api/info")
                    if code == 200 and json.loads(data)["name"] == "OpenPlod":
                        break
                except (URLError, TimeoutError):
                    time.sleep(0.1)
            else:
                raise RuntimeError(log.read_text())
            yield base
        finally:
            if server.poll() is None:
                server.terminate()
                try:
                    server.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    server.kill()
                    server.wait(timeout=5)


def ffmpeg(*args, capture=False):
    return subprocess.run(
        ["ffmpeg", "-nostdin", "-v", "error", *map(str, args)],
        check=True, stdout=subprocess.PIPE if capture else None,
    ).stdout


def upload_audio(base, route, path, items, *, filename="clip.wav", mime="audio/wav"):
    boundary = "plaud-fixture-multipart"
    fields = b"".join(
        f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode()
        for key, value in items.items()
    )
    body = fields + (
        f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{filename}"\r\n'
        f'Content-Type: {mime}\r\n\r\n'
    ).encode() + path.read_bytes() + f"\r\n--{boundary}--\r\n".encode()
    return request(base, route, method="POST",
                   headers={"Content-Type": f"multipart/form-data; boundary={boundary}"}, data=body)


def upload(base, path, *, items=None):
    if items is None:
        items = {
            "source_provider": "plaud", "source_transport": "export",
            "source_recording_id": "simulated-883-clip", "recorded_at": "2026-12-20T08:00:00Z",
            "duration_ms": "2000",
        }
    code, _, data = upload_audio(base, "/api/recordings/import", path, items)
    assert code == 201, (code, data)
    return json.loads(data)["data"][0]


def check_replacement(root):
    original, shorter = (root / name for name in ("original.wav", "shorter.wav"))
    ffmpeg("-f", "lavfi", "-i", "sine=frequency=445:sample_rate=48000:duration=2", original)
    ffmpeg("-f", "lavfi", "-i", "sine=frequency=880:sample_rate=48000:duration=1", shorter)
    with vault(root) as base:
        code, _, data = request(
            base, "/api/settings", method="PATCH", headers={"Content-Type": "application/json"},
            data=b'{"autoTranscribe":false,"autoSummarize":false,"autoImport":false,"openWhistleForwarding":false}',
        )
        assert code == 200 and json.loads(data)["success"], data
        imported = upload(base, original)
        assert imported["added"]
        route = f'/api/recordings/{imported["recording"]["id"]}'
        bookmark = {"id": str(uuid.uuid4()), "seconds": 1.5, "label": "Original second half"}
        code, _, data = request(base, route + "/bookmarks", method="POST",
                                headers={"Content-Type": "application/json"}, data=json.dumps(bookmark).encode())
        assert code == 200, (code, data)
        code, _, data = upload_audio(base, route + "/replace-audio", shorter, {"revision": "0"})
        assert code == 409 and json.loads(data)["error"] == "revision_conflict", (code, data)
        assert request(base, route + "/audio")[2] == original.read_bytes()
        print("PASS: stale revision is rejected and leaves the original audio intact")
        code, _, data = upload_audio(base, route + "/replace-audio", shorter, {"revision": "1"})
        assert code == 200 and json.loads(data)["success"], (code, data)
        retry = upload(base, original)
        assert not retry["added"] and retry["recording"]["id"] == imported["recording"]["id"]
        assert retry["recording"]["fingerprint"] == hashlib.sha256(shorter.read_bytes()).hexdigest()
        print("PASS: re-import of the original under the same source ID resolves to the replacement")
    with vault(root) as base:
        code, _, audio = request(base, route + "/audio")
        assert code == 200 and audio == shorter.read_bytes()
        assert len(ffmpeg("-i", shorter, "-f", "s16le", "-", capture=True)) == 48000 * 2
        before = json.loads(request(base, route)[2])["data"]
        assert before["revision"] == 2 and before["durationSeconds"] == 2 and before["status"] == "pending", before
        assert before["sourceRecordingId"] == "simulated-883-clip"
        bookmarks = json.loads(request(base, route + "/bookmarks")[2])["data"]
        assert len(bookmarks) == 1 and bookmarks[0]["id"] == bookmark["id"] and bookmarks[0]["seconds"] == 1.5
        print("PASS: after restart, 1 second of replacement audio retains the catalog duration of 2 seconds")
        print("PASS: the bookmark at 1.5 seconds and the original source ID both survive replacement")


def add_wave_cue_points(path, points):
    def chunk(name, body):
        return name + struct.pack("<I", len(body)) + body + bytes(len(body) % 2)

    raw = path.read_bytes()
    assert raw[:4] == b"RIFF" and raw[8:12] == b"WAVE"
    cues = b"".join(struct.pack("<II4sIII", marker_id, offset, b"data", 0, 0, offset)
                    for marker_id, offset in points)
    labels = b"adtl" + b"".join(chunk(b"labl", struct.pack("<I", marker_id) + b"Synthetic cue\x00")
                               for marker_id, _ in points)
    contents = raw[8:] + chunk(b"cue ", struct.pack("<I", len(points)) + cues) + chunk(b"LIST", labels)
    path.write_bytes(b"RIFF" + struct.pack("<I", len(contents)) + contents)


def check_markers(root):
    marked = root / "marked.wav"
    ffmpeg("-f", "lavfi", "-i", "sine=frequency=445:sample_rate=48000:duration=2", marked)
    add_wave_cue_points(marked, [(1, 12000), (2, 36000)])
    with vault(root) as base:
        code, _, data = request(
            base, "/api/settings", method="PATCH", headers={"Content-Type": "application/json"},
            data=b'{"autoTranscribe":false,"autoSummarize":false,"autoImport":false,"openWhistleForwarding":false}',
        )
        assert code == 200 and json.loads(data)["success"], data
        imported = upload(base, marked)
        assert imported["added"]
        route = f'/api/recordings/{imported["recording"]["id"]}'
    with vault(root) as base:
        code, _, audio = request(base, route + "/audio")
        assert code == 200 and audio == marked.read_bytes()
        code, _, data = request(base, route + "/bookmarks")
        assert code == 200 and json.loads(data)["data"] == [], (code, data)
        print("PASS: local WAV playback after restart preserves RIFF cue bytes but creates no OpenPlod bookmarks")
    playback = root / "retrieved.wav"
    playback.write_bytes(audio)
    probe = ["ffprobe", "-v", "error", "-show_chapters", "-of", "json"]
    chapters = json.loads(subprocess.check_output([*probe, str(playback)]))["chapters"]
    assert [(float(c["start_time"]), float(c["end_time"])) for c in chapters] == [(0.25, 0.75), (0.75, 2.0)]
    print("PASS: ffprobe presents cue points at 0.25 and 0.75 seconds as consecutive intervals")
    remuxed = root / "remuxed.wav"
    ffmpeg("-i", playback, "-map_chapters", "0", "-c:a", "copy", remuxed)
    remuxed_chapters = json.loads(subprocess.check_output([*probe, str(remuxed)]))["chapters"]
    assert remuxed_chapters == [], remuxed_chapters
    pcm = [ffmpeg("-i", path, "-f", "s16le", "-", capture=True) for path in (playback, remuxed)]
    assert pcm[0] == pcm[1] and len(pcm[0]) == 96000 * 2
    print("PASS: FFmpeg WAV remux retains all 96000 PCM frames while dropping both cue points")


def check_capture_dates(root):
    folder = root / "incoming"
    folder.mkdir()
    fixtures = {}
    for label, frequency in (("plain", 445), ("explicit", 660), ("sidecar", 880)):
        path = root / f"{label}.wav"
        ffmpeg("-f", "lavfi", "-i", f"sine=frequency={frequency}:sample_rate=48000:duration=2",
               "-write_bext", "1", "-metadata", "origination_date=2020-04-04",
               "-metadata", "origination_time=03:04:05", path)
        fixtures[label] = path
    expected_date = "2021-08-03T18:43:30+02:00"
    sidecar_date = "2022-10-29T18:31:00Z"
    with vault(root) as base:
        code, _, raw = request(
            base, "/api/settings", method="PATCH", headers={"Content-Type": "application/json"},
            data=b'{"autoTranscribe":false,"autoSummarize":false,"autoImport":false,"openWhistleForwarding":false}',
        )
        assert code == 200 and json.loads(raw)["success"], raw
        begin = datetime.now(timezone.utc)
        plain = upload(base, fixtures["plain"], items={})
        end = datetime.now(timezone.utc)
        explicit = upload(base, fixtures["explicit"], items={"recorded_at": expected_date})
        sidecar_audio = folder / fixtures["sidecar"].name
        shutil.copyfile(fixtures["sidecar"], sidecar_audio)
        (folder / "metadata.json").write_text(json.dumps({"id": "test-sidecar", "startTime": sidecar_date}))
        code, _, raw = request(
            base, "/api/recordings/import", method="POST",
            headers={"Content-Type": "application/json"},
            data=json.dumps({"paths": [str(sidecar_audio)]}).encode(),
        )
        assert code == 201, (code, raw)
        sidecar = json.loads(raw)["data"][0]
        duplicate = upload(base, fixtures["plain"], items={"recorded_at": expected_date})
        assert not duplicate["added"] and duplicate["recording"]["id"] == plain["recording"]["id"]
    with vault(root) as base:
        code, _, raw = request(base, "/api/recordings")
        assert code == 200
        by_id = {recording["id"]: recording for recording in json.loads(raw)["data"]}
        assert len(by_id) == 3
        assert begin <= datetime.fromisoformat(by_id[plain["recording"]["id"]]["recordedAt"]) <= end
        assert by_id[explicit["recording"]["id"]]["recordedAt"] == expected_date
        assert by_id[sidecar["recording"]["id"]]["recordedAt"] == sidecar_date
        assert by_id[sidecar["recording"]["id"]]["sourceRecordingId"] == "test-sidecar"
        for label, imported in (("plain", plain), ("explicit", explicit), ("sidecar", sidecar)):
            recording_id = imported["recording"]["id"]
            code, _, audio = request(base, f"/api/recordings/{recording_id}/audio")
            assert code == 200 and audio == fixtures[label].read_bytes()
    print("PASS: bare multipart uses the import-time timestamp despite earlier BWF metadata")
    print("PASS: explicit recorded_at and folder metadata.json preserve their separate capture dates")
    print("PASS: re-uploading identical bytes with a new date leaves the original date unchanged")
    print("PASS: after restart all three downloads retain their original bytes, including BWF metadata")


def check_web_formats(root):
    source = root / "clip.wav"
    ffmpeg("-f", "lavfi", "-i", "sine=frequency=445:sample_rate=48000:duration=2", source)
    mpeg, ogg = (root / f"clip.{extension}" for extension in ("mp3", "ogg"))
    ffmpeg("-i", source, "-c:a", "libmp3lame", mpeg)
    ffmpeg("-i", source, "-c:a", "libopus", ogg)
    cases = [(source, "audio/wav"), (mpeg, "audio/mpeg"), (ogg, "audio/ogg")]
    recordings = []
    with vault(root) as base:
        code, _, data = request(
            base, "/api/settings", method="PATCH", headers={"Content-Type": "application/json"},
            data=b'{"autoTranscribe":false,"autoSummarize":false,"autoImport":false,"openWhistleForwarding":false}',
        )
        assert code == 200 and json.loads(data)["success"], data
        route = "/api/recordings/import"
        code, _, data = upload_audio(base, route, ogg, {}, filename="clip.opus", mime="audio/ogg")
        assert code != 201, (code, data)
        print(f"OBSERVED: .opus upload rejected with HTTP {code}")
        for path, mime in cases:
            code, _, data = upload_audio(base, route, path, {"duration_ms": "2000"}, filename=path.name, mime=mime)
            assert code == 201, (path.suffix, code, data)
            item = json.loads(data)["data"][0]
            assert item["added"]
            recordings.append((item["recording"]["id"], path, mime))
    with vault(root) as base:
        for recording_id, path, mime in recordings:
            code, headers, audio = request(base, f"/api/recordings/{recording_id}/audio")
            assert code == 200 and headers.get_content_type() == mime and audio == path.read_bytes()
            print(f"PASS: {path.name} returns original bytes and type {mime} after restart")
            for engine, executable in (("webkit", ""), ("chromium", str(options.browser or ""))):
                if engine == "chromium" and not executable:
                    continue
                subprocess.run([
                    "node", str(Path(__file__).with_name("openplod-web-playback.mjs")),
                    str(repo), executable, base, recording_id, hashlib.sha256(audio).hexdigest(),
                    engine, path.name,
                ], env={
                    "PATH": f"{Path(bun).parent}:/opt/homebrew/bin:/usr/bin:/bin",
                    "OPENPLOD_TEST_TOKEN": token,
                }, check=True, timeout=25)


def start_resumable(base, original):
    code, _, data = request(
        base, "/api/mobile/clients", method="POST",
        headers={"Content-Type": "application/json"},
        data=b'{"name":"Synthetic phone","platform":"android","permissions":["upload"]}',
    )
    assert code == 201, (code, data)
    phone_token = json.loads(data)["data"]["token"]
    metadata = {
        "sourceProvider": "plaud", "sourceRecordingId": "simulated-883-clip",
        "recordedAt": "2026-12-20T08:00:00Z", "durationMs": 2000,
    }
    fingerprint = hashlib.sha256(original).hexdigest()
    headers = {"X-OpenPlod-Token": phone_token, "Content-Type": "application/json"}
    code, _, data = request(
        base, "/api/mobile/uploads", method="POST", headers=headers,
        data=json.dumps({"fingerprint": fingerprint, "size": len(original),
                         "filename": "clip.wav", "metadata": metadata}).encode(),
    )
    assert code == 201, (code, data)
    transfer_id = json.loads(data)["data"]["transferId"]
    chunk = original[:64 * 1024]
    code, confirmation, data = request(base, f"/api/mobile/uploads/{transfer_id}", method="PUT", headers={
        "X-OpenPlod-Token": phone_token,
        "Content-Type": "application/octet-stream",
        "Content-Range": f"bytes 0-{len(chunk)-1}/{len(original)}",
        "X-Chunk-SHA256": hashlib.sha256(chunk).hexdigest(),
    }, data=chunk)
    assert code == 200 and int(confirmation["Upload-Offset"]) == len(chunk), (code, data)
    print(f"PASS: paired mobile upload committed {len(chunk)} bytes before server shutdown")
    return phone_token, transfer_id, len(chunk)


subprocess.run(
    [*sandbox, sys.executable, "-c",
     f"import socket; s=socket.socket(); assert s.connect_ex(('192.0.2.1',9)) == {errno.EPERM}"],
    check=True, timeout=3,
)
print("PASS: macOS network profile denies outbound TCP to a non-loopback test address")

with tempfile.TemporaryDirectory() as work:
    root = Path(work)
    if options.metadata:
        check_capture_dates(root)
        sys.exit(0)
    if options.replace:
        check_replacement(root)
        sys.exit(0)
    if options.markers:
        check_markers(root)
        sys.exit(0)
    if options.web_formats:
        check_web_formats(root)
        sys.exit(0)
    input_audio = root / "incoming.wav"
    replacement = root / "other.wav"
    ffmpeg("-f", "lavfi", "-i", "sine=frequency=445:sample_rate=48000:duration=2", input_audio)
    ffmpeg("-f", "lavfi", "-i", "sine=frequency=880:sample_rate=48000:duration=2", replacement)
    original = input_audio.read_bytes()

    with vault(root) as base:
        code, _, data = request(
            base, "/api/settings", method="PATCH", headers={"Content-Type": "application/json"},
            data=b'{"autoTranscribe":false,"autoSummarize":false,"autoImport":false,"openWhistleForwarding":false}',
        )
        assert code == 200 and json.loads(data)["success"], data
        if options.resumable:
            phone_token, transfer_id, offset = start_resumable(base, original)
        else:
            result = upload(base, input_audio)
            assert result["added"]
            recording_id = result["recording"]["id"]
            assert Path(result["recording"]["filePath"]).read_bytes() == original
            print("PASS: normal multipart import persists identical local WAV bytes with no Plaud account")
            repeated = upload(base, input_audio)
            assert not repeated["added"] and repeated["recording"]["id"] == recording_id
            same_id = upload(base, replacement)
            assert not same_id["added"] and same_id["recording"]["id"] == recording_id
            assert Path(result["recording"]["filePath"]).read_bytes() == original
            print("PASS: existing source ID or identical bytes deduplicate to original, preserving its audio")
    if options.resumable:
        with vault(root) as base:
            command = Path(__file__).with_name("openplod-mobile-resume.mjs")
            result = subprocess.run(
                [*sandbox, bun, str(command), str(repo), base, str(input_audio), transfer_id, str(offset)],
                env={"PATH": str(Path(bun).parent) + ":/opt/homebrew/bin:/usr/bin:/bin",
                     "OPENPLOD_TEST_TOKEN": phone_token},
                timeout=15, capture_output=True, text=True,
            )
            if result.returncode:
                sys.stderr.write(result.stderr)
                result.check_returncode()
            for line in result.stderr.splitlines():
                print(line)
            recording_id = json.loads(result.stdout)["recordingId"]
    input_audio.unlink()
    replacement.unlink()

    with vault(root) as base:
        code, _, raw = request(base, "/api/recordings")
        assert code == 200
        records = json.loads(raw)["data"]
        assert len(records) == 1 and records[0]["id"] == recording_id
        assert records[0]["sourceTransport"] == ("mobile" if options.resumable else "export")
        assert records[0]["sourceProvider"] == "plaud"
        print("PASS: independent backend restart finds the same item and source provenance in SQLite")
        path = f"/api/recordings/{recording_id}/audio"
        code, headers, playback = request(base, path)
        assert code == 200 and headers.get_content_type() == "audio/wav" and playback == original
        code, headers, tail = request(base, path, headers={"Range": "bytes=-4096"})
        assert code == 206 and tail == original[-4096:]
        assert headers["Content-Range"] == f"bytes {len(original)-4096}-{len(original)-1}/{len(original)}"
        print("PASS: playback endpoint returns original bytes and correct 206 when seeking near the end")
        decoded_file = root / "retrieved.wav"
        decoded_file.write_bytes(playback)
        pcm = ffmpeg("-i", decoded_file, "-f", "s16le", "-", capture=True)
        assert len(pcm) == 2 * 48000 * 2
        print("PASS: retrieved copy decodes locally to all 96000 mono sample frames after restart")
        if options.browser:
            subprocess.run(
                [*sandbox, "node", str(Path(__file__).with_name("openplod-web-playback.mjs")),
                 str(repo), str(options.browser.resolve()), base, recording_id,
                 hashlib.sha256(original).hexdigest()],
                env={"PATH": str(Path(bun).parent) + ":/opt/homebrew/bin:/usr/bin:/bin",
                     "OPENPLOD_TEST_TOKEN": token},
                check=True,
                timeout=45,
            )
