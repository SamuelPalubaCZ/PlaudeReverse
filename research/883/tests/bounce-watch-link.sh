#!/bin/bash
set -eu
source_dir="${1:?Pass the pinned Bounce-App source directory}"
scratch="$(mktemp -d)"
trap 'rm -rf "$scratch"' EXIT
cat > "$scratch/main.swift" <<'SWIFT'
import Foundation

for command in WatchLink.Command.allCases {
    precondition(WatchLink.command(in: WatchLink.message(for: command)) == command)
}
precondition(WatchLink.Command.allCases.count == 5)
precondition(WatchLink.command(in: [WatchLink.commandKey: "unknown"]) == nil)
print("five supported commands round-trip; unknown command rejected")

let snapshot = WatchLink.Snapshot(
    isConnected: true, phase: .recording, startedAt: Date(timeIntervalSince1970: 12345),
    highlightCount: 2, updatedAt: Date(timeIntervalSince1970: 12346)
)
let payload = WatchLink.encode(snapshot)
precondition(WatchLink.decodeSnapshot(from: payload) == snapshot)
let data = payload[WatchLink.snapshotKey] as! Data
let base = try JSONSerialization.jsonObject(with: data) as! [String: Any]
precondition(!base.keys.contains("batteryPercent"))
precondition(Set(base.keys) == Set(["isConnected", "phase", "startedAt", "highlightCount", "updatedAt"]))
print("snapshot round-trips; unknown battery remains absent")

func decode(_ fields: [String: Any]) throws -> WatchLink.Snapshot? {
    let encoded = try JSONSerialization.data(withJSONObject: fields)
    return WatchLink.decodeSnapshot(from: [WatchLink.snapshotKey: encoded])
}

var extended = base
extended["futureField"] = 42
let decodedExtended = try decode(extended)
precondition(decodedExtended == snapshot)
print("additional unknown JSON field accepted")

var beforeNewField = base
beforeNewField.removeValue(forKey: "highlightCount")
let decodedBeforeNewField = try decode(beforeNewField)
precondition(decodedBeforeNewField == nil)
print("snapshot missing required highlightCount discarded")

let phases: [WatchLink.Snapshot.Phase] = [.idle, .recording, .paused]
let titles = phases.map { WatchLink.Snapshot(phase: $0).primaryActionTitle }
precondition(titles == ["Record", "Stop", "Resume"])
print("primary action labels: " + titles.joined(separator: " / "))
SWIFT
printf '%s\n' 'Bounce WatchLink.swift · source revision 2412335dfa0a8eae618d5d536e0f78621cdf6976' \
  'Foundation-only contract; no watch, phone or Bluetooth session.'
swiftc "$source_dir/app/Shared/WatchLink.swift" "$scratch/main.swift" -o "$scratch/watch-link"
"$scratch/watch-link"
