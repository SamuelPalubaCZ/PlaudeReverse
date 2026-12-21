#!/bin/bash
# Pass full checkouts at the revisions listed in revize.csv. Runs on macOS, no USB device needed.
set -eu
cd "$1"
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
sed -n '72,106p' leo-6C656F/Bounce-App/app/Bounce/Device/Models/DeviceModels.swift > "$tmp/model.swift"
cat >> "$tmp/model.swift" <<'SWIFT'
let sn = "8830000000000000"
print("Synthetic 883 |",PlaudModel(serialNumber:sn).displayName,"| supported:",PlaudModel.isSupportedSerial(sn))
SWIFT
swift "$tmp/model.swift"
cd Plaud-AI/plaud-sdk-public
swiftc ios/PlaudTemplateApp/Common/{DeviceDisplayHelper,AudioExportFormatOption}.swift ios/Tests/DeviceModelWhitelistContractTest.swift -o "$tmp/contract"
"$tmp/contract"
