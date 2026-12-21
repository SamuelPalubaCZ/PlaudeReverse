#!/usr/bin/env python3
"""Exercise Bounce's upstream Live Activity controller with local framework stand-ins."""
from pathlib import Path
import subprocess
import sys
import tempfile

live = Path(sys.argv[1]) / "app/Bounce/LiveActivity"
files = {
    "RecordingActivityAttributes.swift": {"import ActivityKit"},
    "RecordingLiveActivityController.swift": {"import ActivityKit"},
    "RecordingIntents.swift": {"import AppIntents"},
}
harness = r"""
import Foundation

typealias LocalizedStringResource = String
struct ResultValue: IntentResult {}
protocol IntentResult {}
extension IntentResult where Self == ResultValue {
    static func result() -> ResultValue { ResultValue() }
}
protocol LiveActivityIntent {}
protocol ActivityAttributes {
    associatedtype ContentState
}
struct ActivityContent<State> {
    let state: State
    let staleDate: Date?
}
struct ActivityAuthorizationInfo {
    @MainActor static var enabled = true
    @MainActor var areActivitiesEnabled: Bool { Self.enabled }
}
enum DismissalPolicy { case immediate }
@MainActor
final class Activity<Attributes: ActivityAttributes> {
    let attributes: Attributes
    private(set) var content: ActivityContent<Attributes.ContentState>
    private(set) var ended = false

    init(_ attributes: Attributes, _ content: ActivityContent<Attributes.ContentState>) {
        self.attributes = attributes
        self.content = content
    }
    static func request(
        attributes: Attributes,
        content: ActivityContent<Attributes.ContentState>,
        pushType: String?
    ) throws -> Activity {
        precondition(pushType == nil)
        let activity = Activity(attributes, content)
        Tracker.activities.append(activity as AnyObject)
        return activity
    }
    func update(_ next: ActivityContent<Attributes.ContentState>) async { content = next }
    func end(_ final: ActivityContent<Attributes.ContentState>, dismissalPolicy: DismissalPolicy)
        async
    {
        content = final
        ended = true
    }
}
@MainActor
enum Tracker { static var activities: [AnyObject] = [] }
enum RecordingState {
    case idle
    case paused(sessionId: Int)
    case recording(sessionId: Int, startedAt: Date)
}
@MainActor
final class DeviceManager {
    static let shared = DeviceManager()
    var calls: [String] = []
    func pauseRecord() { calls.append("pause") }
    func resumeRecord() { calls.append("resume") }
    func stopRecord() { calls.append("stop") }
}

@main
struct Runner {
    @MainActor static func main() async throws {
        let controller = RecordingLiveActivityController.shared
        controller.sync(.paused(sessionId: 1), deviceName: "Synthetic")
        precondition(Tracker.activities.isEmpty)
        print("PASS a first paused state does not create a Live Activity")

        let anchor = Date(timeIntervalSinceNow: -15)
        ActivityAuthorizationInfo.enabled = false
        controller.sync(.recording(sessionId: 1, startedAt: anchor), deviceName: "Synthetic")
        precondition(Tracker.activities.isEmpty)
        ActivityAuthorizationInfo.enabled = true
        controller.sync(.recording(sessionId: 1, startedAt: anchor), deviceName: "Synthetic")
        precondition(Tracker.activities.count == 1)
        let activity = Tracker.activities[0] as! Activity<RecordingActivityAttributes>
        precondition(activity.content.state.startedAt == anchor)
        precondition(!activity.content.state.isPaused)

        _ = try await PauseRecordingIntent().perform()
        precondition(DeviceManager.shared.calls == ["pause"])
        precondition(!activity.content.state.isPaused)
        controller.sync(.paused(sessionId: 1), deviceName: "Synthetic")
        await until { activity.content.state.isPaused }
        precondition(activity.content.state.pausedElapsed >= 15)
        print("PASS tapping Pause sends a request; the activity changes when paused state is published")

        _ = try await ResumeRecordingIntent().perform()
        precondition(DeviceManager.shared.calls == ["pause", "resume"])
        precondition(activity.content.state.isPaused)
        controller.sync(.recording(sessionId: 1, startedAt: Date()), deviceName: "Synthetic")
        await until { !activity.content.state.isPaused }
        precondition(activity.content.state.startedAt == anchor)
        print("PASS resume keeps the original timer anchor even with a newer supplied start")

        _ = try await StopRecordingIntent().perform()
        precondition(DeviceManager.shared.calls == ["pause", "resume", "stop"])
        precondition(!activity.ended)
        controller.sync(.idle, deviceName: "Synthetic")
        await until { activity.ended }
        print("PASS tapping Stop sends a request; the activity ends on the idle state")
    }

    @MainActor static func until(_ ready: () -> Bool) async {
        let deadline = Date(timeIntervalSinceNow: 2)
        while !ready() {
            precondition(Date() < deadline)
            await Task.yield()
        }
    }
}
"""

with tempfile.TemporaryDirectory(prefix="bounce-live-activity-") as work:
    folder = Path(work)
    inputs = []
    for name, imports in files.items():
        path = folder / name
        source = (live / name).read_text()
        path.write_text("\n".join(line for line in source.splitlines() if line not in imports))
        inputs.append(str(path))
    test = folder / "Runner.swift"
    test.write_text(harness)
    executable = folder / "check"
    subprocess.run(["swiftc", *inputs, str(test), "-o", str(executable)], check=True)
    subprocess.run([executable], check=True)
