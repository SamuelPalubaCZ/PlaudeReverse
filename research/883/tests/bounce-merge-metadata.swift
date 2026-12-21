import Foundation

@main
struct BounceMergeMetadataTest {
    static func main() throws {
        let start = Date(timeIntervalSince1970: 100)
        let transcript = Transcript(
            segments: [TranscriptSegment(text: "synthetic", start: 0.25, end: 0.75, speaker: "1")],
            localeIdentifier: "cs-CZ",
            createdAt: start)
        let first = Recording(sessionId: 100, deviceSN: "test", duration: 7, createdAt: start,
                              transcript: transcript, highlights: [1, 3], speakerNames: ["1": "A"])
        let second = Recording(sessionId: 110, deviceSN: "test", duration: 8,
                               createdAt: start.addingTimeInterval(10),
                               transcript: transcript, highlights: [0.5], speakerNames: ["1": "B"])
        let initial = RecordingMergePlan.stitch([
            .init(recording: first, start: 0, duration: 2),
            .init(recording: second, start: 2, duration: 1.5)
        ], mergedAt: start.addingTimeInterval(50))

        precondition(initial.transcript?.segments.map { $0.start } == [0.25, 2.25])
        precondition(initial.transcript?.segments.map { $0.speaker } == ["1", "2"])
        precondition(initial.speakerNames == ["1": "A", "2": "B"] && !initial.needsAuthoritativePass)
        precondition(initial.parts.map { $0.recordedAt } == [first.createdAt, second.createdAt])
        precondition(initial.parts.map { $0.duration } == [2, 1.5])
        print("PASS Metadata uses actual part placements, while source recording dates remain separate")

        precondition(initial.highlights == [1, 2.5, 3])
        precondition(initial.highlights!.last! > initial.parts[0].duration)
        print("PASS An out-of-range mark in the first part is carried into the audio span of the second")

        let previouslyMerged = Recording(sessionId: 999, deviceSN: "test", duration: 3.5,
                                         createdAt: first.createdAt, transcript: initial.transcript,
                                         highlights: initial.highlights, parts: initial.parts)
        let third = Recording(sessionId: 120, deviceSN: "test",
                              createdAt: start.addingTimeInterval(20), highlights: [0.5])
        let repeated = RecordingMergePlan.stitch([
            .init(recording: previouslyMerged, start: 0, duration: 3.5),
            .init(recording: third, start: 3.5, duration: 1)
        ], mergedAt: start.addingTimeInterval(60))

        let encoded = try JSONEncoder().encode(repeated.parts)
        let decoded = try JSONDecoder().decode([RecordingPart].self, from: encoded)
        precondition(decoded.map { $0.sessionId } == [999, 120])
        precondition(repeated.highlights == [1, 2.5, 3, 4])
        print("PASS Repeated merge serializes direct parents only, while retaining shifted marks")

        precondition(repeated.transcript?.isLivePreview == true && repeated.needsAuthoritativePass)
        print("PASS A part without transcript marks the stitched text incomplete")
    }
}
