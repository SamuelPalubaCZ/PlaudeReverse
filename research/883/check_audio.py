"""Inspect or compare local audio exports without printing filenames or tags."""
import argparse
from fractions import Fraction
import hashlib
import json
from pathlib import Path
import struct
import subprocess
import sys

AUDIO_SUFFIXES = {".mp3", ".wav", ".ogg", ".opus", ".flac", ".m4a"}
INPUT_OPTIONS = [
    "-v", "error",
    "-protocol_whitelist", "file",
    "-format_whitelist", "mp3,wav,ogg,flac,mov,mp4,m4a,3gp,3g2,mj2",
]
BYTES_PER_SAMPLE = 8
TIME_TAGS = {"creation_time", "date", "origination_date", "origination_time", "time_reference"}


def describe_tags(section):
    tags = section.pop("tags", {})
    return {
        "populated_tag_count": sum(bool(value.strip()) for value in tags.values()),
        "populated_time_fields": sorted(
            name for name, value in tags.items() if name in TIME_TAGS and value.strip()
        ),
    }


def last_signal_frames(chunk, channels):
    samples = struct.unpack(f"<{len(chunk) // BYTES_PER_SAMPLE}d", chunk)
    last = [None] * channels
    missing = channels
    for frame_start in range(len(samples) - channels, -1, -channels):
        for channel in range(channels):
            if last[channel] is None and samples[frame_start + channel] != 0:
                last[channel] = frame_start // channels
                missing -= 1
        if not missing:
            break
    return last


def decoded_audio(path, stream_number, stream, *, channel=None, tail_detail=False):
    channels = int(stream["channels"]) if channel is None else 1
    rate = int(stream["sample_rate"])
    if channels <= 0 or rate <= 0:
        raise ValueError("Invalid audio parameters")

    channel_filter = [] if channel is None else ["-af", f"pan=mono|c0=c{channel}"]
    command = [
        "ffmpeg", "-nostdin", "-xerror", *INPUT_OPTIONS, "-i", str(path),
        "-map", f"0:a:{stream_number}", *channel_filter, "-c:a", "pcm_f64le", "-f", "f64le", "-",
    ]
    digest = hashlib.sha256()
    size = 0
    frame_bytes = BYTES_PER_SAMPLE * channels
    chunk_bytes = max(1, (1024 * 1024) // frame_bytes) * frame_bytes
    last_signal = [None] * channels
    with subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as decoder:
        for chunk in iter(lambda: decoder.stdout.read(chunk_bytes), b""):
            digest.update(chunk)
            if tail_detail and len(chunk) % frame_bytes == 0:
                offset = size // frame_bytes
                for index, frame in enumerate(last_signal_frames(chunk, channels)):
                    if frame is not None:
                        last_signal[index] = offset + frame
            size += len(chunk)
        if decoder.wait():
            raise ValueError("Audio decoder failed")

    frames, remainder = divmod(size, frame_bytes)
    if frames == 0 or remainder:
        raise ValueError("Empty or incomplete sample frame")
    layout = stream.get("channel_layout") if channel is None else "mono"
    if layout in (None, "unknown"):
        layout = {1: "mono", 2: "stereo"}.get(channels)
    result = {
        "sample_format": "pcm_f64le",
        "sample_rate_hz": rate,
        "channels": channels,
        "channel_layout": layout,
        "sample_frames": frames,
        "duration_seconds": frames / rate,
        "sha256": digest.hexdigest(),
    }
    if tail_detail:
        result["digital_silence_tail"] = [
            {
                "channel_zero_based": index,
                "last_nonzero_frame_zero_based": last,
                "trailing_zero_frames": frames if last is None else frames - last - 1,
                "trailing_zero_ms": (frames if last is None else frames - last - 1) * 1000 / rate,
            }
            for index, last in enumerate(last_signal)
        ]
    return result


def inspect_timeline(path, stream_number, stream):
    tick = Fraction(stream["time_base"])
    sample_rate = int(stream["sample_rate"])
    if tick <= 0 or sample_rate <= 0:
        raise ValueError("Invalid timeline parameters")
    command = [
        "ffprobe", *INPUT_OPTIONS, "-select_streams", f"a:{stream_number}",
        "-show_frames", "-show_entries", "frame=pts,nb_samples",
        "-of", "compact", "-i", str(path),
    ]
    frames = missing_frames = gap_count = overlap_count = 0
    largest_gap = largest_overlap = Fraction(0)
    start = previous_end = None
    with subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, text=True) as probe:
        for line in probe.stdout:
            parts = line.rstrip().split("|")
            if parts[0] != "frame":
                continue
            fields = dict(part.split("=", 1) for part in parts[1:] if "=" in part)
            frames += 1
            try:
                timestamp = int(fields["pts"]) * tick
                samples = int(fields["nb_samples"])
            except (KeyError, ValueError):
                missing_frames += 1
                previous_end = None
                continue
            if start is None:
                start = timestamp
            if previous_end is not None:
                difference = timestamp - previous_end
                if difference > tick:
                    gap_count += 1
                    largest_gap = max(largest_gap, difference)
                elif difference < -tick:
                    overlap_count += 1
                    largest_overlap = max(largest_overlap, -difference)
            previous_end = timestamp + Fraction(samples, sample_rate)
        if probe.wait():
            raise ValueError("Audio timeline probe failed")
    return {
        "frame_count": frames,
        "missing_timestamp_or_sample_count": missing_frames,
        "tick_ms": float(tick * 1000),
        "first_available_timestamp_ms": float(start * 1000) if start is not None else None,
        "gap_count": gap_count,
        "maximum_gap_ms": float(largest_gap * 1000),
        "overlap_count": overlap_count,
        "maximum_overlap_ms": float(largest_overlap * 1000),
    }


def inspect_riff(file, actual_bytes):
    """Check the outer RIFF/WAVE length and the boundaries of top-level chunks."""
    file.seek(0)
    header = file.read(12)
    if len(header) != 12 or header[:4] != b"RIFF" or header[8:12] != b"WAVE":
        return {"status": "unsupported_container"}

    declared_bytes = 8 + struct.unpack("<I", header[4:8])[0]
    boundary = min(actual_bytes, declared_bytes)
    issues = []
    if declared_bytes != actual_bytes:
        issues.append("file_length_mismatch")
    offset = 12
    counts = {b"fmt ": 0, b"data": 0}
    chunk_count = 0
    while offset < boundary:
        if boundary - offset < 8:
            issues.append("incomplete_chunk_header")
            break
        file.seek(offset)
        kind, payload_bytes = struct.unpack("<4sI", file.read(8))
        end = offset + 8 + payload_bytes
        if end > boundary:
            issues.append("incomplete_chunk_payload")
            break
        offset = end + payload_bytes % 2
        if offset > boundary:
            issues.append("missing_padding_byte")
            break
        chunk_count += 1
        if kind in counts:
            counts[kind] += 1
    if not counts[b"fmt "]:
        issues.append("missing_complete_format_chunk")
    if not counts[b"data"]:
        issues.append("missing_complete_data_chunk")
    return {
        "status": "inconsistent" if issues else "ok",
        "declared_bytes": declared_bytes,
        "complete_chunks": chunk_count,
        "issues": issues,
    }


def inspect(path, *, channel_detail=False, metadata_detail=False, timeline_detail=False,
            tail_detail=False, riff_detail=False):
    if not path.is_file() or path.suffix.lower() not in AUDIO_SUFFIXES:
        raise ValueError("Expected a supported audio file")
    start = path.stat()
    with path.open("rb") as file:
        riff = inspect_riff(file, start.st_size) if riff_detail else None
        file.seek(0)
        digest = hashlib.file_digest(file, "sha256").hexdigest()
    entries = "format=format_name,duration:stream=codec_name,sample_rate,channels,channel_layout,duration"
    if timeline_detail:
        entries += ",time_base"
    if metadata_detail:
        entries += ":format_tags:stream_tags:chapter=start_time,end_time:chapter_tags"
    info = json.loads(subprocess.run(
        [
            "ffprobe", *INPUT_OPTIONS, "-select_streams", "a", "-show_entries", entries,
            "-of", "json", "-i", str(path),
        ],
        stdin=subprocess.DEVNULL, capture_output=True, check=True,
    ).stdout)
    streams = info.get("streams")
    if not streams:
        raise ValueError("No audio streams")
    media_format = info.get("format", {})
    metadata = None
    if metadata_detail:
        metadata = {
            "container": describe_tags(media_format),
            "audio_tracks": [describe_tags(stream) for stream in streams],
            "chapters": [
                {
                    "start_time": chapter.get("start_time"),
                    "end_time": chapter.get("end_time"),
                    **describe_tags(chapter),
                }
                for chapter in info.get("chapters", [])
            ],
        }
    decoded = [
        decoded_audio(path, number, stream, tail_detail=tail_detail)
        for number, stream in enumerate(streams)
    ]
    if timeline_detail:
        for number, (stream, audio) in enumerate(zip(streams, decoded)):
            audio["timeline"] = inspect_timeline(path, number, stream)
    if channel_detail:
        for number, (stream, audio) in enumerate(zip(streams, decoded)):
            by_samples = {}
            for channel in range(audio["channels"]):
                samples = audio if audio["channels"] == 1 else decoded_audio(
                    path, number, stream, channel=channel
                )
                if samples["sample_frames"] != audio["sample_frames"]:
                    raise ValueError("Channel extraction changed the decoded frame count")
                by_samples.setdefault(samples["sha256"], []).append(channel)
            audio["channel_sample_groups"] = [
                {"channels_zero_based": indexes, "pcm_sha256": digest}
                for digest, indexes in by_samples.items()
            ]
    end = path.stat()
    if (start.st_ino, start.st_size, start.st_mtime_ns) != (end.st_ino, end.st_size, end.st_mtime_ns):
        raise ValueError("Audio file changed during inspection")
    result = {
        "sha256": digest,
        "bytes": start.st_size,
        "format": media_format,
        "audio": streams,
        "decode": "ok",
        "decoded_audio": decoded,
    }
    if metadata is not None:
        result["metadata"] = metadata
    if riff is not None:
        result["riff"] = riff
    return result


def compare(first, second):
    # For exact comparison, retain each stream's sampling grid and channel order.
    left, right = first["decoded_audio"], second["decoded_audio"]
    axes = ("sample_rate_hz", "channels", "channel_layout", "sample_format")
    comparable = len(left) == len(right) and all(
        a["channel_layout"] is not None and all(a[key] == b[key] for key in axes)
        for a, b in zip(left, right)
    )
    decoded_equal = None
    if comparable:
        decoded_equal = all(
            a["sample_frames"] == b["sample_frames"] and a["sha256"] == b["sha256"]
            for a, b in zip(left, right)
        )
    return {
        "file_bytes_equal": first["sha256"] == second["sha256"],
        "decoded_samples_equal": decoded_equal,
    }


def check_duration(audio, expected_ms, tolerance_ms):
    tracks = []
    for track in audio["decoded_audio"]:
        rate = track["sample_rate_hz"]
        difference = track["sample_frames"] * 1000 - expected_ms * rate
        tracks.append({
            "difference_ms": difference / rate,
            "within_tolerance": abs(difference) <= tolerance_ms * rate,
        })
    return {
        "expected_ms": expected_ms,
        "tolerance_ms": tolerance_ms,
        "tracks": tracks,
        "within_tolerance": all(track["within_tolerance"] for track in tracks),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("file", type=Path)
    parser.add_argument("--compare", type=Path, metavar="REFERENCE")
    parser.add_argument("--expect-duration-ms", type=int, metavar="MS")
    parser.add_argument("--duration-tolerance-ms", type=int, metavar="MS")
    parser.add_argument("--channel-detail", action="store_true", help="Group channels with identical decoded samples")
    parser.add_argument("--metadata-detail", action="store_true",
                        help="Show tag counts, date-field presence and chapter offsets without tag values")
    parser.add_argument("--timeline-detail", action="store_true",
                        help="Measure timestamp gaps and overlaps for each audio track")
    parser.add_argument("--tail-detail", action="store_true",
                        help="Measure trailing digital silence separately in every channel")
    parser.add_argument("--riff-detail", action="store_true",
                        help="Check ordinary RIFF/WAVE length and top-level chunk boundaries")
    args = parser.parse_args()
    if args.expect_duration_ms is not None and args.expect_duration_ms <= 0:
        parser.error("--expect-duration-ms must be positive")
    if args.duration_tolerance_ms is not None:
        if args.duration_tolerance_ms < 0:
            parser.error("--duration-tolerance-ms must be nonnegative")
        if args.expect_duration_ms is None:
            parser.error("--duration-tolerance-ms requires --expect-duration-ms")
    try:
        options = {
            "channel_detail": args.channel_detail,
            "metadata_detail": args.metadata_detail,
            "timeline_detail": args.timeline_detail,
            "tail_detail": args.tail_detail,
            "riff_detail": args.riff_detail,
        }
        first = inspect(args.file.resolve(), **options)
        result = first
        if args.compare is not None:
            second = inspect(args.compare.resolve(), **options)
            result = {"audio_file": first, "reference": second, **compare(first, second)}
        if args.expect_duration_ms is not None:
            result["duration_check"] = check_duration(
                first, args.expect_duration_ms, args.duration_tolerance_ms or 0
            )
        print(json.dumps(result, indent=2))
    except (OSError, ValueError, KeyError, ZeroDivisionError, struct.error,
            subprocess.CalledProcessError):
        sys.exit("Kontrola selhala. Ověř soubor, jeho stabilitu a dostupnost ffmpeg a ffprobe.")
    if args.riff_detail:
        inspected = [first] if args.compare is None else [first, second]
        if any(audio["riff"]["status"] != "ok" for audio in inspected):
            sys.exit(4)
    if args.expect_duration_ms is not None and not result["duration_check"]["within_tolerance"]:
        sys.exit(3)


if __name__ == "__main__":
    main()
