"""Measure Offscribe's AVFoundation readers with known stereo WAV signals."""
import math
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import wave

repo = Path(sys.argv[1])
asr = repo / "iosApp/Offscribe/Asr"
swift = r"""
import Foundation

struct SpeechToTextError: Error { let message: String }

enum OggOpusFileReader {
    static func isOgg(_ url: URL) -> Bool { false }
    static func isNotOpus(_ error: Error) -> Bool { false }
    static func read(_ url: URL, sampleRate: Double, onProgress: (Double) -> Void,
                     onChunk: ([Float]) throws -> Void) throws -> Double {
        fatalError("WAV fixtures must not touch the Ogg path")
    }
}

func rms(_ samples: [Float]) -> Double {
    sqrt(samples.reduce(0.0) { $0 + Double($1) * Double($1) } / Double(samples.count))
}

for path in CommandLine.arguments.dropFirst() {
    let url = URL(fileURLWithPath: path)
    let unstreamed = try MonoAudio.read(url, maxSeconds: 2)
    var streamed: [Float] = []
    let duration = try AudioFileReader.read(url) { streamed += $0 }
    precondition(unstreamed.sampleRate == 16000 && unstreamed.samples.count == 16000)
    precondition(duration == 1 && streamed.count == 16000)
    print(rms(unstreamed.samples), rms(streamed))
}
"""
samples = [round(10_000 * math.sin(2 * math.pi * 440 * frame / 16_000)) for frame in range(16_000)]
with tempfile.TemporaryDirectory() as work:
    root = Path(work)
    inputs = []
    for name, right in [("same", samples), ("opposite", [-x for x in samples]), ("left-only", [0] * len(samples))]:
        wav = root / f"{name}.wav"
        with wave.open(str(wav), "wb") as stream:
            stream.setparams((2, 2, 16_000, len(samples), "NONE", "not compressed"))
            stream.writeframes(b"".join(struct.pack("<hh", a, b) for a, b in zip(samples, right)))
        inputs.append(wav)
    main = root / "main.swift"
    main.write_text(swift)
    binary = root / "run"
    subprocess.run(
        ["swiftc", str(asr / "MonoAudio.swift"), str(asr / "AudioFileReader.swift"), str(main), "-o", str(binary)],
        check=True,
    )
    out = subprocess.check_output([str(binary), *map(str, inputs)], text=True)
    same, opposite, left_only = [tuple(map(float, line.split())) for line in out.splitlines()]
    assert all(value > 0.1 for value in same)
    assert all(value < 1e-6 for value in opposite)
    assert all(abs(one / both - 0.5) < 1e-6 for one, both in zip(left_only, same))
    print("PASS: Offscribe test reader and streaming ASR reader output 16000 frames of mono per second")
    print(f"PASS: in-phase stereo RMS is {same[0]:.6f} and {same[1]:.6f}")
    print("PASS: opposite-polarity stereo cancels in both readers; left-only RMS is half the in-phase value")
