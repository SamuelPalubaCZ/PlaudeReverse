import Foundation
import Speech

let wanted = Locale(identifier: "cs-CZ")
let czech = await SpeechTranscriber.supportedLocale(equivalentTo: wanted)
let installed = await SpeechTranscriber.installedLocales
let dictation = await DictationTranscriber.supportedLocale(equivalentTo: wanted)
print("SpeechTranscriber.isAvailable=\(SpeechTranscriber.isAvailable)")
print("SpeechTranscriber.cs-CZ=\(czech?.identifier(.bcp47) ?? "unsupported")")
print("SpeechTranscriber.cs-CZ.installed=\(installed.contains { $0.language.languageCode?.identifier == "cs" })")
print("DictationTranscriber.cs-CZ=\(dictation?.identifier(.bcp47) ?? "unsupported")")
let dictationInstalled = await DictationTranscriber.installedLocales
print("DictationTranscriber.cs-CZ.installed=\(dictationInstalled.contains { $0.language.languageCode?.identifier == "cs" })")
