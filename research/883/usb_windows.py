"""Compare present Windows USB device trees without saving instance IDs or product names."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re
import subprocess
import sys


USB_ID = re.compile(r"USB\\VID_([0-9A-F]{4})&PID_([0-9A-F]{4})(?:&MI_([0-9A-F]{2}))?\\.+")
COM_PORT = re.compile(r"\((COM[0-9]{1,5})\)$", re.IGNORECASE)
CLASSES = {"usb", "ports", "media", "audioendpoint", "diskdrive", "volume", "wpd", "hidclass"}
SERVICES = {"usbccgp", "usbser", "usbaudio", "usbaudio2", "usbstor", "uaspstor", "disk"}

# Read PnP properties only. Instance IDs and friendly names stay in this subprocess's output
# and in the parser's memory, and are excluded from the saved evidence.
QUERY = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$devices = @(Get-PnpDevice -PresentOnly)
$keys = @('DEVPKEY_Device_Parent', 'DEVPKEY_Device_Service', 'DEVPKEY_Device_ProblemCode')
$properties = @{}
if ($devices.Count) {
    $rows = @(Get-PnpDeviceProperty -InstanceId @($devices.InstanceId) -KeyName $keys -ErrorAction SilentlyContinue)
    foreach ($row in $rows) {
        if (-not $properties.ContainsKey($row.InstanceId)) {
            $properties[$row.InstanceId] = @{}
        }
        $properties[$row.InstanceId][$row.KeyName] = $row.Data
    }
    if ($properties.Count -eq 0) { throw 'No PnP device properties were returned' }
}
$result = @(
    foreach ($device in $devices) {
        $p = $properties[$device.InstanceId]
        if ($null -eq $p) { $p = @{} }
        [PSCustomObject]@{
            id = $device.InstanceId
            parent = $p['DEVPKEY_Device_Parent']
            service = $p['DEVPKEY_Device_Service']
            problem = $p['DEVPKEY_Device_ProblemCode']
            class = $device.Class
            name = $device.FriendlyName
        }
    }
)
ConvertTo-Json -InputObject $result -Depth 3 -Compress
"""


def snapshot(rows):
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise ValueError("invalid PnP device list")
    devices = {row["id"].upper(): row for row in rows if isinstance(row.get("id"), str)}
    roots = {}
    for instance in devices:
        match = USB_ID.fullmatch(instance)
        if match and not match[3]:
            roots[instance] = []

    for instance, row in devices.items():
        current = instance
        visited = set()
        # The nearest USB hardware node owns the descendants. A hub must not absorb
        # another physical USB device or its interfaces.
        while current in devices and current not in roots and current not in visited:
            visited.add(current)
            parent = devices[current].get("parent")
            current = parent.upper() if isinstance(parent, str) else ""
        if current not in roots:
            continue

        match = USB_ID.fullmatch(instance)
        interface = match[3].lower() if match and match[3] else None
        device_class = str(row.get("class")).lower()
        service = str(row.get("service")).lower()
        problem = row.get("problem")
        name = row.get("name")
        port = COM_PORT.search(name) if device_class == "ports" and isinstance(name, str) else None
        fields = ["device" if current == instance else "child"]
        if interface is not None:
            fields.append(f"interface={interface}")
        fields.extend((
            f"class={device_class if device_class in CLASSES else '?'}",
            f"service={service if service in SERVICES else '?'}",
            f"problem={problem if type(problem) is int and 0 <= problem <= 65535 else '?'}",
        ))
        if port:
            fields.append(f"port={port[1].upper()}")
        roots[current].append(" ".join(fields))

    result = Counter()
    for instance, nodes in roots.items():
        vendor, product, _ = USB_ID.fullmatch(instance).groups()
        signature = f"{vendor.lower()}:{product.lower()} [{'; '.join(sorted(nodes))}]"
        result[signature] += 1
    return result


def read_snapshot():
    if sys.platform != "win32":
        raise RuntimeError("live PnP collection requires Windows")
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", QUERY],
        check=True, capture_output=True, timeout=60,
    )
    return snapshot(json.loads(result.stdout.decode("utf-8-sig")))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("before", "compare"))
    parser.add_argument("baseline", type=Path)
    args = parser.parse_args()
    try:
        current = read_snapshot()
        if args.action == "before":
            with args.baseline.open("x", encoding="utf-8") as file:
                file.write(json.dumps(current, indent=2, sort_keys=True) + "\n")
        else:
            saved = Counter(json.loads(args.baseline.read_text(encoding="utf-8")))
            print(json.dumps({"plus": current - saved, "minus": saved - current}, indent=2, sort_keys=True))
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        # Windows errors can contain instance identifiers. Keep raw stderr out of the report.
        parser.exit(1, f"USB snapshot failed ({type(error).__name__})\n")


if __name__ == "__main__":
    main()
