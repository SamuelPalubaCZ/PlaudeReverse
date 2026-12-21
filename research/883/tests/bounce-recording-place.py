#!/usr/bin/env python3
"""Exercise Bounce's location attribution with an in-memory library and fake GPS."""
from pathlib import Path
import subprocess
import sys
import tempfile

root = Path(sys.argv[1]) / "app/Bounce"
place_store = (root / "Location/PlaceStore.swift").read_text()
model = (root / "Device/Models/RecordingPlace.swift").read_text()
stubs = r'''
@MainActor
final class LocationCapture {
    static let shared = LocationCapture()
    var isAuthorized = true
    var requests: [RecordingPlace.Source] = []
    func currentPlace(source: RecordingPlace.Source) async -> RecordingPlace? {
        requests.append(source)
        return RecordingPlace(latitude: 50, longitude: 14, source: source)
    }
}

@MainActor
final class DeliverySettings {
    static let shared = DeliverySettings()
    var geotagRecordings = true
}

struct Recording {
    var id: String
    var sessionId: Int
    var createdAt: Date
    var duration: TimeInterval = 10
    var place: RecordingPlace?
}

@MainActor
final class RecordingStore {
    static let shared = RecordingStore()
    var recordings: [Recording] = []
    func recording(id: String) -> Recording? { recordings.first { $0.id == id } }
    func update(id: String, _ apply: (inout Recording) -> Void) {
        guard let index = recordings.firstIndex(where: { $0.id == id }) else {
            preconditionFailure("Missing test recording")
        }
        apply(&recordings[index])
    }
}

@MainActor
final class SyncManager {
    static let shared = SyncManager()
    func refreshLibrary() {}
}
'''

cases = r'''
@MainActor
func waitUntil(_ condition: () -> Bool) async throws {
    for _ in 0..<100 {
        if condition() { return }
        try await Task.sleep(for: .milliseconds(5))
    }
    preconditionFailure("Expected test event did not occur")
}

@MainActor
func verify() async throws {
    let places = PlaceStore.shared
    let store = RecordingStore.shared
    let location = LocationCapture.shared
    let now = Date()
    store.recordings = [
        Recording(id: "old", sessionId: 1, createdAt: now.addingTimeInterval(-2400)),
        Recording(id: "fresh", sessionId: 2, createdAt: now.addingTimeInterval(-120)),
        Recording(id: "future", sessionId: 3, createdAt: now.addingTimeInterval(3600))
    ]

    places.captureAtSyncIfUseful(recordingId: "old", sessionId: 1)
    places.captureAtSyncIfUseful(recordingId: "fresh", sessionId: 2)
    try await waitUntil { store.recording(id: "fresh")?.place != nil }
    precondition(store.recording(id: "old")?.place == nil)
    precondition(location.requests == [.sync])
    precondition(store.recording(id: "fresh")?.place?.isApproximate == true)
    print("PASS: recent sync gets a labeled approximation; a recording older than 30 minutes stays untagged")

    places.captureAtSyncIfUseful(recordingId: "future", sessionId: 3)
    try await waitUntil { store.recording(id: "future")?.place != nil }
    precondition(location.requests == [.sync, .sync])
    print("OBSERVED: a future timestamp also passes the sync age check")

    places.captureAtRecordStart(sessionId: 4)
    try await waitUntil { places.hasPending(sessionId: 4) }
    store.recordings.append(Recording(id: "started", sessionId: 4, createdAt: now))
    precondition(places.applyIfAvailable(to: "started", sessionId: 4))
    precondition(store.recording(id: "started")?.place?.origin == .recordStart)
    precondition(!places.hasPending(sessionId: 4))
    print("PASS: simulated phone location is attached after audio arrives")

    func place(_ source: RecordingPlace.Source) -> RecordingPlace {
        RecordingPlace(latitude: 51, longitude: 14, source: source)
    }
    precondition(PlaceStore.write(place(.calendar), to: "fresh"))
    precondition(PlaceStore.write(place(.recordStart), to: "fresh"))
    precondition(!PlaceStore.write(place(.sync), to: "fresh"))
    precondition(PlaceStore.write(place(.manual), to: "fresh"))
    precondition(!PlaceStore.write(place(.recordStart), to: "fresh"))
    precondition(store.recording(id: "fresh")?.place?.origin == .manual)
    print("PASS: manual > record-start > calendar > sync; weaker updates cannot overwrite")
    print("No iPhone location service, SDK, BLE connection or real recordings used.")
}

try await verify()
'''

with tempfile.TemporaryDirectory() as work:
    script = Path(work) / "VerifyBouncePlace.swift"
    script.write_text("\n".join((model, place_store, stubs, cases)), encoding="utf-8")
    subprocess.run(["swift", str(script)], check=True)
