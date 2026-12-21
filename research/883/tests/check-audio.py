"""Test the export inspector on known synthetic exports."""
from fractions import Fraction
from pathlib import Path
import json
import shutil
import struct
import subprocess
import sys
import tempfile
import wave

inspector = Path(__file__).resolve().parents[1] / "check_audio.py"


def ffmpeg(*args):
    subprocess.run(["ffmpeg", "-nostdin", "-v", "error", *map(str, args)], check=True)


def inspect(path, reference=None, *, channel_detail=False, metadata_detail=False,
            timeline_detail=False, tail_detail=False):
    command = [sys.executable, str(inspector), str(path)]
    if channel_detail:
        command.append("--channel-detail")
    if metadata_detail:
        command.append("--metadata-detail")
    if timeline_detail:
        command.append("--timeline-detail")
    if tail_detail:
        command.append("--tail-detail")
    if reference is not None:
        command.extend(["--compare", str(reference)])
    result = subprocess.run(command, capture_output=True, check=True, text=True)
    assert path.name not in result.stdout
    return json.loads(result.stdout)


def check_ogg(path, exit_code):
    result = subprocess.run(
        [sys.executable, str(inspector.with_name("check_ogg.py")), str(path)],
        capture_output=True, text=True,
    )
    assert result.returncode == exit_code, (result.returncode, result.stderr)
    assert path.name not in result.stdout
    return json.loads(result.stdout)


def check_duration(path, expected_ms, tolerance_ms, exit_code):
    result = subprocess.run(
        [sys.executable, str(inspector), str(path),
         "--expect-duration-ms", str(expected_ms),
         "--duration-tolerance-ms", str(tolerance_ms)],
        capture_output=True, text=True,
    )
    assert result.returncode == exit_code, (result.returncode, result.stderr)
    assert path.name not in result.stdout
    return json.loads(result.stdout)


def check_riff(path, exit_code):
    result = subprocess.run(
        [sys.executable, str(inspector), str(path), "--riff-detail"],
        capture_output=True, text=True,
    )
    assert result.returncode == exit_code, (result.returncode, result.stderr)
    assert path.name not in result.stdout
    return json.loads(result.stdout)


with tempfile.TemporaryDirectory() as work:
    root = Path(work)
    wav = root / "synthetic recording.wav"
    clone = root / "copy.wav"
    flac = root / "different container.flac"
    trimmed = root / "short export.wav"
    resampled = root / "different rate.wav"
    lossy = root / "lossy.mp3"
    ogg = root / "complete.ogg"
    cut_ogg = root / "missing final page.ogg"
    multitrack = root / "two track lengths.m4a"
    continuous = root / "continuous timestamps.m4a"
    timestamp_gap = root / "timestamp gap.m4a"
    timestamp_overlap = root / "timestamp overlap.m4a"
    invalid = root / "invalid.wav"
    stereo = root / "different channels.wav"
    swapped = root / "swapped channels.wav"
    doubled = root / "copied mono.wav"
    ffmpeg("-f", "lavfi", "-i", "sine=frequency=445:sample_rate=48000:duration=3", wav)
    shutil.copyfile(wav, clone)
    ffmpeg("-i", wav, "-metadata", "title=Private marker", "-c:a", "flac", flac)
    ffmpeg("-i", wav, "-t", "2.9935", trimmed)
    ffmpeg("-i", wav, "-ar", "16000", resampled)
    ffmpeg("-i", wav, "-c:a", "libmp3lame", lossy)
    wave_bytes = wav.read_bytes()
    assert wave_bytes[:4] == b"RIFF" and wave_bytes[8:12] == b"WAVE"
    assert check_riff(wav, 0)["riff"]["status"] == "ok"

    odd_chunk = b"JUNK" + struct.pack("<I", 3) + b"abc"
    padded_wave = root / "odd ancillary chunk.wav"
    padded_header = wave_bytes[:4] + struct.pack("<I", len(wave_bytes) + len(odd_chunk) + 1 - 8)
    padded_wave.write_bytes(padded_header + wave_bytes[8:] + odd_chunk + b"\0")
    assert check_riff(padded_wave, 0)["riff"]["status"] == "ok"

    missing_pad = root / "missing trailing padding.wav"
    missing_pad.write_bytes(padded_wave.read_bytes()[:-1])
    assert "missing_padding_byte" in check_riff(missing_pad, 4)["riff"]["issues"]

    damaged_chunk = root / "truncated ancillary payload.wav"
    damaged_chunk.write_bytes(padded_wave.read_bytes()[:-2])
    result = check_riff(damaged_chunk, 4)
    assert "incomplete_chunk_payload" in result["riff"]["issues"]
    assert "file_length_mismatch" in result["riff"]["issues"]
    assert result["decoded_audio"] == inspect(wav)["decoded_audio"]
    assert inspect(damaged_chunk, wav)["decoded_samples_equal"]

    assert check_riff(lossy, 4)["riff"]["status"] == "unsupported_container"
    print("PASS: RIFF detects missing metadata and padding despite identical decoded samples")
    ffmpeg("-i", wav, "-c:a", "libopus", ogg)
    ffmpeg("-i", wav, "-i", trimmed, "-map", "0:a", "-map", "1:a", "-c:a", "alac", multitrack)
    ffmpeg("-i", wav, "-c:a", "alac", continuous)
    ffmpeg("-i", wav, "-af", r"asetpts=PTS+if(gte(T\,1)\,0.5/TB\,0)", "-c:a", "alac", timestamp_gap)
    ffmpeg("-i", wav, "-af", r"asetpts=PTS-if(gte(T\,1)\,0.05/TB\,0)", "-c:a", "alac", timestamp_overlap)
    # Ogg pages have a fixed 27-byte header followed by lacing values and payload.
    data = ogg.read_bytes()
    offset = 0
    pages = []
    while offset < len(data):
        assert data[offset:offset + 4] == b"OggS"
        last_page = offset
        lacing_end = offset + 27 + data[offset + 26]
        offset = lacing_end + sum(data[offset + 27:lacing_end])
        pages.append(data[last_page:offset])
    assert offset == len(data)
    cut_ogg.write_bytes(data[:last_page])
    assert len(pages) >= 5
    assert check_ogg(ogg, 0)["streams"][0]["ending_flag"]
    assert check_ogg(cut_ogg, 2)["streams"][0]["ending_flag"] is False
    page_gap = root / "missing interior page.ogg"
    page_gap.write_bytes(b"".join(pages[:3] + pages[4:]))
    gap_status = check_ogg(page_gap, 2)["streams"][0]
    assert gap_status["missing_sequence_numbers"] == 1 and gap_status["ending_flag"]
    late_page = root / "late page.ogg"
    late_page.write_bytes(b"".join(pages[:3] + [pages[4], pages[3]] + pages[5:]))
    late_status = check_ogg(late_page, 2)["streams"][0]
    assert late_status["missing_sequence_numbers"] == 0 and late_status["out_of_order_pages"] == 1
    duplicate_page = root / "duplicate page.ogg"
    duplicate_page.write_bytes(b"".join(pages[:4] + pages[3:]))
    assert check_ogg(duplicate_page, 2)["streams"][0]["repeated_pages"] == 1
    partial_page = root / "partial page.ogg"
    partial_page.write_bytes(data[:-1])
    assert check_ogg(partial_page, 2)["framing"] == "truncated_payload"
    joined = root / "two joined streams.ogg"
    second_ogg = root / "second logical stream.ogg"
    ffmpeg("-i", wav, "-c:a", "libopus", second_ogg)
    joined.write_bytes(data + second_ogg.read_bytes())
    assert len(check_ogg(joined, 0)["streams"]) == 2
    joined.write_bytes(data * 2)
    assert check_ogg(joined, 2)["reused_serials"] == 1
    print("PASS: Ogg page scan separates late, missing, repeated and truncated pages from a complete chain")
    invalid.write_bytes(b"not audio")
    ffmpeg("-f", "lavfi", "-i", "sine=frequency=445:sample_rate=48000:duration=1",
           "-f", "lavfi", "-i", "sine=frequency=915:sample_rate=48000:duration=1",
           "-filter_complex", "[0:a][1:a]amerge=inputs=2", stereo)
    ffmpeg("-i", stereo, "-af", "pan=stereo|c0=c1|c1=c0", swapped)
    ffmpeg("-i", wav, "-af", "pan=stereo|c0=c0|c1=c0", doubled)

    full = inspect(wav)
    stream = full["decoded_audio"][0]
    assert full["decode"] == "ok" and stream["sample_frames"] == 144_000
    assert stream["sample_rate_hz"] == 48_000 and stream["channels"] == 1
    print("PASS: counts all 144000 decoded sample frames in a three-second WAV")

    identical = inspect(clone, wav)
    assert identical["file_bytes_equal"] and identical["decoded_samples_equal"]
    wrapped = inspect(flac, wav)
    assert not wrapped["file_bytes_equal"] and wrapped["decoded_samples_equal"]
    assert "Private marker" not in repr(wrapped)
    print("PASS: detects identical WAV copy and identical samples across WAV and FLAC")

    same_samples = inspect(timestamp_gap, continuous, timeline_detail=True)
    assert same_samples["decoded_samples_equal"] and not same_samples["file_bytes_equal"]
    audio = same_samples["audio_file"]
    assert audio["decoded_audio"][0]["duration_seconds"] == 3
    assert Fraction(audio["format"]["duration"]) == Fraction("3.5")
    assert Fraction(same_samples["reference"]["format"]["duration"]) == 3
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "a:0", "-show_frames", "-show_streams",
         "-show_entries", "stream=time_base,sample_rate:frame=pts,nb_samples",
         "-of", "json", str(timestamp_gap)], capture_output=True, check=True, text=True,
    )
    timeline = json.loads(probe.stdout)
    rate = int(timeline["streams"][0]["sample_rate"])
    tick = Fraction(timeline["streams"][0]["time_base"])
    frames = timeline["frames"]
    gaps = [
        (after["pts"] - before["pts"]) * tick - Fraction(before["nb_samples"], rate)
        for before, after in zip(frames, frames[1:])
    ]
    assert [gap for gap in gaps if gap] == [Fraction("0.5")]
    stats = audio["decoded_audio"][0]["timeline"]
    assert stats["frame_count"] == len(frames)
    assert stats["missing_timestamp_or_sample_count"] == 0
    assert stats["gap_count"] == 1 and stats["maximum_gap_ms"] == 500
    assert stats["overlap_count"] == 0 and stats["first_available_timestamp_ms"] == 0
    baseline = same_samples["reference"]["decoded_audio"][0]["timeline"]
    assert baseline["gap_count"] == baseline["overlap_count"] == 0
    print("PASS: exact sample equality can coexist with a 500 ms timestamp gap inside the recording")

    overlapping = inspect(timestamp_overlap, timeline_detail=True)["decoded_audio"][0]["timeline"]
    assert overlapping["gap_count"] == 0 and overlapping["overlap_count"] == 1
    assert overlapping["maximum_overlap_ms"] == 50
    mp3_timeline = inspect(lossy, timeline_detail=True)["decoded_audio"][0]["timeline"]
    assert mp3_timeline["first_available_timestamp_ms"] > 0
    assert mp3_timeline["gap_count"] == mp3_timeline["overlap_count"] == 0
    print("PASS: measures a 50 ms overlap; initial MP3 encoder delay is separate from internal discontinuities")

    shorter = inspect(trimmed, wav)
    assert shorter["audio_file"]["decode"] == "ok"
    assert not shorter["decoded_samples_equal"]
    assert stream["sample_frames"] - shorter["audio_file"]["decoded_audio"][0]["sample_frames"] == 312
    print("PASS: detects loss of 312 sample frames even though the trimmed audio decodes")

    exact = check_duration(wav, 3000, 0, 0)
    assert exact["duration_check"]["within_tolerance"]
    short_duration = check_duration(trimmed, 3000, 6, 3)["duration_check"]
    assert short_duration["tracks"][0]["difference_ms"] == -6.5
    assert check_duration(trimmed, 3000, 7, 0)["duration_check"]["within_tolerance"]
    assert check_duration(wav, 2900, 50, 3)["duration_check"]["tracks"][0]["difference_ms"] == 100
    assert check_duration(wav, 2900, 100, 0)["duration_check"]["within_tolerance"]
    print("PASS: exact duration, both mismatch directions and inclusive duration tolerance")

    tracks = check_duration(multitrack, 3000, 0, 3)["duration_check"]["tracks"]
    assert [track["within_tolerance"] for track in tracks] == [True, False]
    track_timelines = [track["timeline"] for track in inspect(multitrack, timeline_detail=True)["decoded_audio"]]
    assert len(track_timelines) == 2 and all(track["frame_count"] > 0 for track in track_timelines)
    assert all(track["gap_count"] == track["overlap_count"] == 0 for track in track_timelines)
    print("PASS: a short second audio track fails the duration check")

    assert check_duration(ogg, 3000, 0, 0)["decode"] == "ok"
    cut = check_duration(cut_ogg, 3000, 1, 3)
    assert cut["decode"] == "ok" and cut["duration_check"]["tracks"][0]["difference_ms"] < -1
    print(f'PASS: decoder accepts Ogg without final page but duration differs by '
          f'{cut["duration_check"]["tracks"][0]["difference_ms"]:.1f} ms')

    mp3 = root / "complete 16 kHz.mp3"
    truncated_mp3 = root / "missing final MP3 frames.mp3"
    ffmpeg("-i", wav, "-ac", "1", "-ar", "16000", "-b:a", "64k", "-write_xing", "1", mp3)
    packets = json.loads(subprocess.check_output([
        "ffprobe", "-v", "error", "-select_streams", "a", "-show_packets",
        "-show_entries", "packet=pos,pts_time", "-of", "json", str(mp3),
    ]))["packets"]
    cutoff = next(int(packet["pos"]) for packet in packets if float(packet["pts_time"]) > 2.25)
    truncated_mp3.write_bytes(mp3.read_bytes()[:cutoff])
    intact_mp3 = check_duration(mp3, 3000, 60, 0)
    prefix_mp3 = check_duration(truncated_mp3, 3000, 60, 3)
    assert intact_mp3["format"]["duration"] == prefix_mp3["format"]["duration"]
    assert prefix_mp3["decode"] == "ok"
    assert prefix_mp3["decoded_audio"][0]["duration_seconds"] < 2.4
    print("PASS: MP3 prefix retains the nominal duration and decodes, but fails the decoded-length check")

    incomparable = inspect(resampled, wav)
    assert incomparable["decoded_samples_equal"] is None
    changed = inspect(lossy, wav)
    assert changed["decoded_samples_equal"] is False
    print("PASS: rate changes are marked incomparable; lossy export differs on the same sampling grid")

    failed = subprocess.run(
        [sys.executable, str(inspector), str(invalid)],
        capture_output=True, text=True,
    )
    assert failed.returncode != 0 and not failed.stdout
    assert invalid.name not in failed.stderr
    print("PASS: invalid audio fails without exposing its filename")

    left = inspect(stereo, swapped, channel_detail=True)
    channels = left["audio_file"]["decoded_audio"][0]["channel_sample_groups"]
    reversed_channels = left["reference"]["decoded_audio"][0]["channel_sample_groups"]
    assert [group["channels_zero_based"] for group in channels] == [[0], [1]]
    assert [group["pcm_sha256"] for group in channels] == [
        group["pcm_sha256"] for group in reversed(reversed_channels)
    ]
    assert left["decoded_samples_equal"] is False
    print("PASS: identifies two distinct channels and detects their reversed order")

    original_mono = inspect(wav, doubled, channel_detail=True)
    repeated = original_mono["reference"]["decoded_audio"][0]["channel_sample_groups"]
    assert repeated == [{"channels_zero_based": [0, 1], "pcm_sha256": stream["sha256"]}]
    assert original_mono["decoded_samples_equal"] is None
    print("PASS: stereo container with two exact copies of mono is detected as one sample group")

    padded = root / "equal duration with silenced right channel.wav"
    complete = root / "equal duration reference.wav"
    for path, right_frames in ((padded, 24_000), (complete, 144_000)):
        with wave.open(str(path), "wb") as file:
            file.setparams((2, 2, 48_000, 0, "NONE", "not compressed"))
            file.writeframes(struct.pack("<hh", 500, -500) * right_frames
                             + struct.pack("<hh", 500, 0) * (144_000 - right_frames))
    result = inspect(padded, complete, tail_detail=True)
    assert result["decoded_samples_equal"] is False
    first = result["audio_file"]["decoded_audio"][0]
    reference = result["reference"]["decoded_audio"][0]
    assert first["sample_frames"] == reference["sample_frames"] == 144_000
    assert first["digital_silence_tail"] == [
        {"channel_zero_based": 0, "last_nonzero_frame_zero_based": 143_999,
         "trailing_zero_frames": 0, "trailing_zero_ms": 0},
        {"channel_zero_based": 1, "last_nonzero_frame_zero_based": 23_999,
         "trailing_zero_frames": 120_000, "trailing_zero_ms": 2500},
    ]
    assert all(channel["trailing_zero_ms"] == 0 for channel in reference["digital_silence_tail"])
    print("PASS: same decoded duration, but 2500 ms of digital silence in only the right channel")

    silence = root / "all silent.wav"
    with wave.open(str(silence), "wb") as file:
        file.setparams((1, 2, 48_000, 0, "NONE", "not compressed"))
        file.writeframes(bytes(48_000 * 2))
    assert inspect(silence, tail_detail=True)["decoded_audio"][0]["digital_silence_tail"] == [
        {"channel_zero_based": 0, "last_nonzero_frame_zero_based": None,
         "trailing_zero_frames": 48_000, "trailing_zero_ms": 1000},
    ]
    print("PASS: fully silent mono channel has no last nonzero frame")

    broadcast_wave = root / "broadcast.wav"
    ffmpeg("-i", wav, "-write_bext", "1",
           "-metadata", "origination_date=2020-04-04",
           "-metadata", "origination_time=03:04:05",
           "-metadata", "time_reference=44100", broadcast_wave)
    broadcast = inspect(broadcast_wave, wav, metadata_detail=True)
    assert broadcast["decoded_samples_equal"] and not broadcast["file_bytes_equal"]
    metadata = broadcast["audio_file"]["metadata"]
    assert metadata["container"]["populated_time_fields"] == ["creation_time", "date", "time_reference"]
    assert broadcast["reference"]["metadata"]["container"]["populated_time_fields"] == []
    assert "2020-04-04" not in repr(broadcast) and "03:04:05" not in repr(broadcast)
    print("PASS: BWF date and time fields are detected without revealing their values or changing the samples")

    chapters = root / "chapters.txt"
    chapters.write_text(
        ";FFMETADATA1\n" "title=Private recording title\n"
        "[CHAPTER]\nTIMEBASE=1/1000\nSTART=250\nEND=800\ntitle=Private marker\n"
    )
    marked = root / "chapters.mp3"
    ffmpeg("-i", wav, "-f", "ffmetadata", "-i", chapters,
           "-map_metadata", "1", "-map_chapters", "1", marked)
    marked_report = inspect(marked, metadata_detail=True)
    assert marked_report["metadata"]["chapters"] == [{
        "start_time": "0.250000", "end_time": "0.800000",
        "populated_tag_count": 1, "populated_time_fields": [],
    }]
    assert "Private recording title" not in repr(marked_report)
    assert "Private marker" not in repr(marked_report)
    print("PASS: MP3 chapter offsets survive inspection without exposing the chapter or recording title")
    print("Synthetic beeps only; no Plaud recording or network used.")
