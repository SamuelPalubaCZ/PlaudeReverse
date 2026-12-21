"""Compare AVFoundation and FFmpeg on two synthetic local export formats."""
import json
from pathlib import Path
import subprocess
import tempfile


root = Path(__file__).resolve().parents[1]
inspector = root / "check_audio.py"
swift = r'''
import Foundation
import AVFoundation

for path in CommandLine.arguments.dropFirst() {
    let source = try AVAudioFile(forReading: URL(fileURLWithPath: path))
    let buffer = AVAudioPCMBuffer(pcmFormat: source.processingFormat, frameCapacity: 4096)!
    var decoded: AVAudioFramePosition = 0

    while decoded < source.length {
        let request = AVAudioFrameCount(min(Int64(buffer.frameCapacity), source.length - decoded))
        try source.read(into: buffer, frameCount: request)
        precondition(buffer.frameLength > 0, "Audio ended before AVAudioFile.length")
        decoded += Int64(buffer.frameLength)
    }
    print("\(Int(source.fileFormat.sampleRate)) \(source.fileFormat.channelCount) \(decoded)")
}
'''

with tempfile.TemporaryDirectory() as work:
    temporary = Path(work)
    wav = temporary / "signal.wav"
    mp3 = temporary / "signal.mp3"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=445:sample_rate=16000:duration=2",
         "-c:a", "pcm_s16le", str(wav)],
        check=True,
    )
    subprocess.run(["ffmpeg", "-v", "error", "-i", str(wav), "-c:a", "libmp3lame", str(mp3)], check=True)
    verify = temporary / "Verify.swift"
    verify.write_text(swift)
    native_results = subprocess.check_output(["swift", str(verify), str(wav), str(mp3)], text=True).splitlines()
    for path, native in zip((wav, mp3), native_results, strict=True):
        report = json.loads(subprocess.check_output(
            ["python3", str(inspector), str(path), "--expect-duration-ms", "2000"],
        ))
        track = report["decoded_audio"][0]
        expected = (track["sample_rate_hz"], track["channels"], track["sample_frames"])
        native_rate, native_channels, native_frames = map(int, native.split())
        assert (native_rate, native_channels) == expected[:2]
        if path == wav:
            assert native_frames == expected[2]
        else:
            metadata = json.loads(subprocess.check_output(
                ["ffprobe", "-v", "error", "-select_streams", "a", "-show_packets",
                 "-show_entries", "packet_side_data=skip_samples,discard_padding", "-of", "json", str(mp3)],
            ))
            side_data = [item for packet in metadata["packets"] for item in packet.get("side_data_list", [])]
            padding = sum(item.get("skip_samples", 0) + item.get("discard_padding", 0) for item in side_data)
            assert padding > 0
            print(f"MP3: FFprobe reports {padding} samples of combined skip and discard metadata.")
        print(f"{path.suffix[1:].upper()}: AVFoundation decoded {native_frames}, FFmpeg {expected[2]} mono frames at {expected[0]} Hz.")
    print("Synthetic files only; no phone, remote network, recorder or sound output used.")
