#!/bin/bash
set -eu
source_dir="${1:?Pass the pinned Bounce-App source directory}"
scratch="$(mktemp -d)"
trap 'rm -rf "$scratch"' EXIT
cat > "$scratch/main.swift" <<'SWIFT'
import Foundation

var latch = BatteryAlertLatch(threshold: 20)
func notify(_ value: Int?, charging: Bool = false, connected: Bool = true) -> Bool {
    latch.shouldNotify(level: value, isCharging: charging, isConnected: connected)
}

precondition(!notify(0))
precondition(!notify(nil))
precondition(notify(20))
precondition(!notify(20, connected: false))
latch = BatteryAlertLatch(threshold: 20, isLatched: latch.isLatched)
precondition(!notify(20))
precondition(!notify(25))
precondition(!notify(20))
precondition(!notify(26))
precondition(notify(20))
print("0/nil ignored; first 20 warns; reconnect/relaunch retain latch; 26 rearms, 25 does not")

precondition(!notify(20, charging: true))
precondition(notify(20))
latch.threshold = 30
precondition(notify(20))
print("charging rearms for next unplugged reading; changing threshold resets the episode")

var estimator = BatteryDrainEstimator()
let epoch = Date(timeIntervalSince1970: 0)
@discardableResult
func observation(_ value: Int?, minute: Int, transferring: Bool = false) -> Bool {
    estimator.record(level: value, at: epoch.addingTimeInterval(Double(minute) * 60),
                     isCharging: false, isConnected: true, isTransferring: transferring)
}

precondition(!observation(82, minute: 0))
precondition(!observation(82, minute: 2))
precondition(!observation(0, minute: 3))
for step in 1...9 { precondition(observation(82 - step, minute: step * 30)) }
precondition(estimator.estimate == nil)
precondition(observation(72, minute: 300))
let estimate = estimator.estimate!
precondition(estimate.percentPerHour == 2 && estimate.levelRange == 72...81)
precondition(estimate.transitionsObserved == 10 && !estimate.containsSuspiciousGap)
print("82 baseline, ten half-hour one-point drops -> 2 points/hour over 72...81")

precondition(!observation(72, minute: 301, transferring: true))
precondition(estimator.estimate == nil && estimator.transitionsInCurrentSpan == 0)
precondition(estimator.observedStepSizes == [1])
print("file transfer ends span but retains observed step sizes")

estimator = BatteryDrainEstimator(minimumTransitions: 2)
precondition(!observation(70, minute: 0))
precondition(observation(69, minute: 1))
precondition(observation(68, minute: 422))
precondition(estimator.estimate?.containsSuspiciousGap == true)
precondition(observation(67, minute: 423))
precondition(!observation(66, minute: 2))
precondition(estimator.estimate == nil)
print("observation gap over six hours is flagged; reversed clock discards the span")
SWIFT
printf '%s\n' 'Bounce battery logic · revision 2412335dfa0a8eae618d5d536e0f78621cdf6976' \
  'Actual pure Swift source; synthetic battery readings, no hardware connection.'
swiftc "$source_dir/app/Bounce/App/BatteryAlertLatch.swift" \
  "$source_dir/app/Bounce/Device/BatteryDrainEstimator.swift" \
  "$scratch/main.swift" -o "$scratch/battery"
"$scratch/battery"
