"""Run Bounce's unmodified silence detector against synthetic stereo WAVs on macOS."""

import argparse
import struct
import subprocess
import tempfile
import wave
from pathlib import Path


SWIFT_TEST = r"""
import Foundation

let directory = URL(fileURLWithPath: CommandLine.arguments[1])
let duration = 5.0
let midpoint = 2.5
let standard = SilenceDetector.Options.default

func detect(_ name: String) -> [SilenceDetector.Segment] {
    guard let segments = SilenceDetector.segments(
        of: directory.appendingPathComponent(name), options: standard
    ) else {
        fatalError("Could not decode \(name)")
    }
    let ranges = segments.map { String(format: "%.2f–%.2f", $0.start, $0.end) }
    print("\(name): \(ranges.joined(separator: ", ")) s kept")
    return segments
}

let leftFirst = detect("left-first.wav")
let rightFirst = detect("right-first.wav")
let silent = detect("silent.wav")
precondition(leftFirst.count == 2)
precondition(leftFirst.gaps(in: duration).contains { $0.start < midpoint && midpoint < $0.end })
precondition(rightFirst.count == 1)
precondition(rightFirst.contains { $0.start < midpoint && midpoint < $0.end })
precondition(silent == [.init(start: 0, end: duration)])
print("PASS: midpoint discarded or retained according to channel order; all-silent control retained.")
"""


def write_wav(path, first_channel, second_channel):
    sample_rate = 16_000
    frames = bytearray()
    for frame in range(5 * sample_rate):
        time = frame / sample_rate
        tone = 12_000 if frame % 40 < 20 else -12_000
        left = tone if any(start <= time < end for start, end in first_channel) else 0
        right = tone if any(start <= time < end for start, end in second_channel) else 0
        frames.extend(struct.pack("<hh", left, right))
    with wave.open(str(path), "wb") as output:
        output.setparams((2, 2, sample_rate, 0, "NONE", "not compressed"))
        output.writeframes(frames)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bounce_checkout", type=Path)
    checkout = parser.parse_args().bounce_checkout.resolve()
    detector = checkout / "app/Bounce/Audio/SilenceDetector.swift"
    outside = [(0.5, 1.5), (3.5, 4.5)]
    middle = [(2, 3)]

    with tempfile.TemporaryDirectory() as temporary:
        directory = Path(temporary)
        write_wav(directory / "left-first.wav", outside, middle)
        write_wav(directory / "right-first.wav", middle, outside)
        write_wav(directory / "silent.wav", [], [])
        swift = directory / "main.swift"
        swift.write_text(SWIFT_TEST, encoding="utf-8")
        binary = directory / "test-silence"
        subprocess.run(["swiftc", str(detector), str(swift), "-o", str(binary)], check=True)
        subprocess.run([str(binary), str(directory)], check=True)


if __name__ == "__main__":
    main()
