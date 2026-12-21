import Foundation

@main
struct BounceAudioAudit {
    static func main() throws {
        let directory = URL(fileURLWithPath: CommandLine.arguments[1], isDirectory: true)
        if CommandLine.arguments.contains("--long") {
            try testLongJoin(in: directory)
            return
        }
        let first = directory.appendingPathComponent("first.mp3")
        let second = directory.appendingPathComponent("second.mp3")
        let incompatible = directory.appendingPathComponent("incompatible.mp3")
        let firstIndex = try MP3Frames.index(of: first)
        let secondIndex = try MP3Frames.index(of: second)
        precondition(firstIndex.sampleRate == 16_000 && firstIndex.channels == 1)
        precondition(firstIndex.frames.first?.sampleCount == 576)
        print("OK: 16 kHz mono, 576 vzorků na rámec, 36 ms na rámec")

        let clipped = directory.appendingPathComponent("trim.mp3")
        let trim = try MP3Frames.write(source: first, keeping: [0.17...1.43], to: clipped)
        let trimIndex = try MP3Frames.index(of: clipped)
        precondition(abs(trimIndex.duration - trim.duration) < 0.0001)
        precondition(trim.duration > 0 && trim.duration < firstIndex.duration)
        print(String(format: "OK: střih 0,17–1,43 s, skutečně zapsáno %.3f s", trim.duration))

        let merged = directory.appendingPathComponent("merge.mp3")
        let firstSource = MP3Frames.MergeSource(url: first, index: firstIndex)
        let secondSource = MP3Frames.MergeSource(url: second, index: secondIndex)
        let joined = try MP3Frames.merge(sources: [firstSource, secondSource], to: merged)
        let joinedIndex = try MP3Frames.index(of: merged)
        precondition(joinedIndex.frames.count == firstIndex.frames.count + secondIndex.frames.count)
        precondition(abs(joined.placements[1].start - firstIndex.duration) < 0.0001)
        print(String(format: "OK: spojení CBR, druhý díl od %.3f s", joined.placements[1].start))

        let output = try Data(contentsOf: merged)
        let firstBytes = try Data(contentsOf: first)
        let secondBytes = try Data(contentsOf: second)
        let originalFrames = [(firstIndex, firstBytes), (secondIndex, secondBytes)].flatMap { index, bytes in
            index.frames.map { frame in bytes.subdata(in: frame.byteOffset ..< frame.byteOffset + frame.byteLength) }
        }
        let outputFrames = joinedIndex.frames.map { frame in
            output.subdata(in: frame.byteOffset ..< frame.byteOffset + frame.byteLength)
        }
        precondition(originalFrames == outputFrames)
        print("OK: všechny zvukové rámce ve spojeném souboru jsou bajtově shodné")

        let mismatch = MP3Frames.MergeSource(url: incompatible, index: try MP3Frames.index(of: incompatible))
        do {
            try MP3Frames.merge(sources: [firstSource, mismatch], to: directory.appendingPathComponent("bad.mp3"))
            preconditionFailure("Očekáváno odmítnutí odlišné vzorkovací frekvence")
        } catch MP3Frames.Failure.formatMismatch {
            print("OK: spojení 16 a 24 kHz odmítnuto")
        }
    }

    static func testLongJoin(in directory: URL) throws {
        let first = directory.appendingPathComponent("first.mp3")
        let second = directory.appendingPathComponent("second.mp3")
        let output = directory.appendingPathComponent("merge.mp3")
        let firstIndex = try MP3Frames.index(of: first)
        let secondIndex = try MP3Frames.index(of: second)
        precondition(firstIndex.sampleRate == 16_000 && firstIndex.channels == 1)
        precondition(firstIndex.duration >= 18_000 && firstIndex.duration < 18_001)

        let sources = [
            MP3Frames.MergeSource(url: first, index: firstIndex),
            MP3Frames.MergeSource(url: second, index: secondIndex)
        ]
        let result = try MP3Frames.merge(sources: sources, to: output)
        let mergedIndex = try MP3Frames.index(of: output)
        precondition(mergedIndex.frames.count == firstIndex.frames.count + secondIndex.frames.count)
        precondition(abs(result.placements[1].start - firstIndex.duration) < 0.0001)
        precondition(abs(mergedIndex.duration - result.duration) < 0.0001)

        print("OK: první syntetický díl má \(firstIndex.frames.count) zvukových rámců")
        print(String(format: "OK: druhý díl začíná na %.3f s; celý soubor má %.3f s",
                     result.placements[1].start, mergedIndex.duration))
        print("OK: spojený výstup má \(result.byteCount) bajtů")
    }
}
