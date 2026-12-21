#!/usr/bin/env python3
"""Print allowlisted capability values from a Plaud Mobile text log."""

import argparse
import json
import re
import sys


FEATURE_MARKER = "deviceNewFeature: wifiOtaSupport="
TIMEOUT_MARKER = (
    "firmwareAutoCheck: 138 NewFeature not received within 5000ms, "
    "deciding with silentBleOtaSupport="
)
BOOLEAN = r"(true|false)(?=\s|$)"
FIELDS = (
    "wifiOtaSupport",
    "wifiResumeSupport",
    "logRetrievalSupport",
    "silentBleOtaSupport",
    "bleManualOtaSupport",
    "dualConnectionSupport",
    "recordingNoticeToggleSupport",
)
FEATURE_FIELDS = re.compile(r"(?:^|\s)(" + "|".join(FIELDS) + ")=" + BOOLEAN)


def capability_events(lines):
    """Keep distinct source rows and exclude unrecognized text from the output."""
    for line_number, line in enumerate(lines, start=1):
        _, marker, value = line.partition(TIMEOUT_MARKER)
        if marker:
            fallback = re.match(BOOLEAN, value)
            if fallback:
                yield {
                    "line": line_number,
                    "event": "firmware_feature_timeout",
                    "fallback_silent_ota": fallback[1] == "true",
                }
            continue

        _, marker, value = line.partition(FEATURE_MARKER)
        if not marker:
            continue
        fields = {}
        duplicates = set()
        for field, active in FEATURE_FIELDS.findall("wifiOtaSupport=" + value):
            if field in fields:
                duplicates.add(field)
            fields[field] = active == "true"
        for field in duplicates:
            del fields[field]
        if fields:
            yield {"line": line_number, "event": "feature_report", "capabilities": fields}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("log", help="Path to one exported text log, or - for stdin")
    args = parser.parse_args()
    try:
        if args.log == "-":
            events = list(capability_events(sys.stdin))
        else:
            with open(args.log, encoding="utf-8-sig") as log:
                events = list(capability_events(log))
    except OSError:
        print("Could not read the text log.", file=sys.stderr)
        return 2
    except UnicodeError:
        print("The input is not a readable UTF-8 text log.", file=sys.stderr)
        return 2
    print(json.dumps({"events": events}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
