import Foundation

@main
struct SDKAudioPolicyAudit {
    static func main() {
        let cases: [(String, Bool, Bool)] = [
            ("mp3", true, true),
            ("wav", true, false),
            ("opus", false, true),
            ("pcm", false, false),
            ("ogg", false, true),
            ("unknown", false, true),
            ("", false, true)
        ]
        for (format, expectedPlayback, expectedTranscriptionGate) in cases {
            let playback = AudioExportFormatOption.isBuiltInPlaybackSupported(forPathOrExtension: format)
            let transcriptionGate = AudioExportFormatOption.isTranscriptionSupported(forPathOrExtension: format)
            precondition(playback == expectedPlayback && transcriptionGate == expectedTranscriptionGate)
            print("\(format.isEmpty ? "(empty)" : format),\(playback),\(transcriptionGate)")
        }
    }
}
