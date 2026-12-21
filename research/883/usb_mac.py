"""Read-only macOS USB comparison. No device opens, names, locations or serials."""
import argparse
import collections
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import plistlib
import subprocess
import sys
import time

HOST_SPEED_MBPS = {1: 12, 2: 1.5, 3: 480, 4: 5000, 5: 10000, 6: 20000}
LEGACY_SPEED_MBPS = {0: 1.5, 1: 12, 2: 480, 3: 5000, 4: 10000, 5: 20000}

def walk(node):
    if isinstance(node, list):
        for item in node:
            yield from walk(item)
    elif isinstance(node, dict):
        yield node
        yield from walk(node.get("IORegistryEntryChildren", []))

def snapshot(tree):
    counts = collections.Counter()
    for node in walk(tree):
        vid, pid = node.get('idVendor'), node.get('idProduct')
        if not all(type(v) is int and 0 <= v <= 65535 for v in (vid,pid)):
            continue
        if 'bInterfaceNumber' in node:
            continue
        cls = node.get('bDeviceClass')
        label = f"{vid:04x}:{pid:04x} class=" + (f"{cls:02x}" if type(cls) is int else "?")
        counts[label] += 1
    return counts

def host_service_labels(node):
    kind = node.get("IOObjectClass")
    if kind == "IOSerialBSDClient":
        for key, prefix, label in (
            ("IOCalloutDevice", "/dev/cu.", "callout"),
            ("IODialinDevice", "/dev/tty.", "dialin"),
        ):
            path = node.get(key)
            if isinstance(path, str) and path.startswith(prefix) and len(path) > len(prefix):
                yield f"host_serial={label}"
    if kind == "AppleUSBAudioEngine":
        yield "host_audio=engine"
    if isinstance(node.get("BSD Name"), str) and node["BSD Name"] and type(node.get("Whole")) is bool:
        yield "host_media=whole" if node["Whole"] else "host_media=slice"


def link_speed_label(node):
    speeds = set()
    for key, mapping in (("USBSpeed", HOST_SPEED_MBPS), ("Device Speed", LEGACY_SPEED_MBPS)):
        code = node.get(key)
        if type(code) is int and code in mapping:
            speeds.add(mapping[code])
    if len(speeds) > 1:
        return "link_mbps=conflict"
    if speeds:
        return f"link_mbps={speeds.pop()}"
    return "link_mbps=unknown"


def interface_snapshot(tree, *, include_services=False, include_device_properties=False,
                       device_aliases=None, include_plaud_filter=False):
    """Report interface descriptors under their nearest USB device."""
    counts = collections.Counter()
    seen = set()
    seen_services = set()
    seen_devices = set()

    def scan(node, device=None, parent_interface=None):
        if isinstance(node, list):
            for item in node:
                scan(item, device, parent_interface)
            return
        if not isinstance(node, dict):
            return
        vid, pid = node.get("idVendor"), node.get("idProduct")
        own_pair = (vid, pid)
        valid_pair = all(type(value) is int and 0 <= value <= 65535 for value in own_pair)
        registry_id = node.get("IORegistryEntryID")
        if "bInterfaceNumber" not in node and "bDeviceClass" in node and valid_pair:
            device = f"{vid:04x}:{pid:04x}"
            if device_aliases is not None:
                # The alias is local to this watch. Never emit the registry ID or a USB string.
                alias = "unknown"
                if type(registry_id) is int and registry_id > 0:
                    alias = device_aliases.setdefault(registry_id, str(len(device_aliases) + 1))
                device += f" instance={alias}"
            parent_interface = None
            if include_device_properties and registry_id not in seen_devices:
                if registry_id is not None:
                    seen_devices.add(registry_id)
                values = []
                for key in ("bcdUSB", "bcdDevice", "bDeviceClass", "USBSpeed", "Device Speed"):
                    value = node.get(key)
                    if type(value) is int and 0 <= value <= 65535:
                        values.append(f"{key.replace(' ', '_')}=0x{value:04x}")
                values.append(link_speed_label(node))
                if device_aliases is not None:
                    product = node.get("USB Product Name")
                    if isinstance(product, str) and product.strip().casefold() == "realtek usb audio device":
                        values.append("product=realtek_usb_audio_device")
                label = f"{device} host_device"
                counts[" ".join((label, *values))] += 1
                if include_plaud_filter and all(
                    node.get(key) == 0xff for key in ("bDeviceClass", "bDeviceSubClass", "bDeviceProtocol")
                ):
                    counts[f"{device} plaud_usb_filter=host_device type=ff/ff/ff"] += 1

        interface_number = node.get("bInterfaceNumber")
        if type(interface_number) is int and type(node.get("bInterfaceClass")) is int:
            if device is None and valid_pair:
                device = f"{vid:04x}:{pid:04x}"
            if device:
                fields = (
                    ("configuration", "bConfigurationValue"),
                    ("interface", "bInterfaceNumber"),
                    ("alternate", "bAlternateSetting"),
                    ("class", "bInterfaceClass"),
                    ("subclass", "bInterfaceSubClass"),
                    ("protocol", "bInterfaceProtocol"),
                )
                attributes = []
                for label, key in fields:
                    value = node.get(key)
                    formatted = f"{value:02x}" if type(value) is int and 0 <= value < 256 else "?"
                    attributes.append(f"{label}={formatted}")
                parent_interface = f"{device} " + " ".join(attributes)
                if registry_id is None or registry_id not in seen:
                    if registry_id is not None:
                        seen.add(registry_id)
                    counts[parent_interface] += 1
                    if include_plaud_filter and all(
                        node.get(key) == 0xff for key in ("bInterfaceClass", "bInterfaceSubClass", "bInterfaceProtocol")
                    ):
                        counts[f"{parent_interface} plaud_usb_filter=host_interface"] += 1

        if include_services and device:
            owner = parent_interface or device
            for label in host_service_labels(node):
                key = (registry_id, label)
                if registry_id is None or key not in seen_services:
                    if registry_id is not None:
                        seen_services.add(key)
                    counts[f"{owner} {label}"] += 1

        scan(node.get("IORegistryEntryChildren", []), device, parent_interface)

    scan(tree)
    return counts

def diff(a,b):
    return {'plus':dict(b-a),'minus':dict(a-b)}


def read_snapshot(kind, *, device_aliases=None, include_plaud_filter=False):
    command = ["/usr/sbin/ioreg", "-a", "-l", "-p"]
    if kind:
        raw = subprocess.check_output([*command, "IOService", "-r", "-c", "IOUSBHostDevice"], timeout=3)
        if raw.strip():
            return interface_snapshot(
                plistlib.loads(raw), include_services=kind in ("services", "watch"),
                include_device_properties=kind == "watch", device_aliases=device_aliases,
                include_plaud_filter=include_plaud_filter,
            )
    # ioreg with -r emits no plist if it matched no service. Confirm an empty
    # device set through the USB plane before reporting it as a valid sample.
    raw = subprocess.check_output([*command, "IOUSB"], timeout=3)
    devices = snapshot(plistlib.loads(raw))
    if kind and devices:
        raise ValueError("USB devices present but the IOService view is empty")
    return devices


def watch_snapshots(out, read, seconds, interval):
    """Write chronological deltas, preserving the last trusted state across read errors."""
    origin = time.monotonic()
    deadline = origin + seconds
    previous = None
    samples = failures = changes = 0

    def record(event, **details):
        row = {
            "event": event,
            "time_utc": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
            "elapsed_ms": round((time.monotonic() - origin) * 1000),
            **details,
        }
        out.write(json.dumps(row, sort_keys=True) + "\n")
        out.flush()

    record("start", seconds=seconds, requested_interval_ms=round(interval * 1000))
    try:
        while time.monotonic() < deadline:
            sample_start = time.monotonic()
            try:
                current = read()
            except (OSError, ValueError, subprocess.SubprocessError) as error:
                failures += 1
                record("read_error", error_type=type(error).__name__)
            else:
                samples += 1
                if previous is None:
                    record("baseline", counts=dict(current))
                elif previous != current:
                    changes += 1
                    record("change", **diff(previous, current))
                previous = current
            pause = min(deadline, sample_start + interval) - time.monotonic()
            if pause > 0:
                time.sleep(pause)
    except KeyboardInterrupt:
        reason = "interrupted"
    else:
        reason = "duration"
    record("end", reason=reason, samples=samples, failures=failures, changes=changes)
    return samples, failures, changes


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--interfaces", action="store_true")
    mode.add_argument("--services", action="store_true")
    parser.add_argument("action", choices=("before", "compare", "watch"))
    parser.add_argument("baseline", type=Path)
    parser.add_argument("--seconds", type=float, help="Watch duration, default 30 seconds")
    parser.add_argument("--interval", type=float, help="Watch sampling interval, default 0.25 seconds")
    parser.add_argument("--group-devices", action="store_true", help="Distinguish USB instances during one watch")
    parser.add_argument("--plaud-filter", action="store_true",
                        help="report exact FF/FF/FF descriptor matches in watch mode")
    args = parser.parse_args()
    if args.action == "watch":
        if args.interfaces or args.services:
            parser.error("watch automatically includes interface and service information")
        seconds = 30 if args.seconds is None else args.seconds
        interval = 0.25 if args.interval is None else args.interval
        if not math.isfinite(seconds) or not 1 <= seconds <= 600:
            parser.error("--seconds must be between 1 and 600")
        if not math.isfinite(interval) or not 0.1 <= interval <= min(5, seconds):
            parser.error("--interval must be at least 0.1 second and at most 5 seconds or the watch duration")
        aliases = {} if args.group_devices else None
        with args.baseline.open("x", encoding="utf-8") as out:
            samples, failures, changes = watch_snapshots(
                out, lambda: read_snapshot("watch", device_aliases=aliases,
                                           include_plaud_filter=args.plaud_filter), seconds, interval,
            )
        print(f"USB watch: {samples} samples, {changes} changes, {failures} read errors")
        return 0 if samples else 1
    if args.seconds is not None or args.interval is not None or args.group_devices or args.plaud_filter:
        parser.error("--seconds, --interval, --group-devices and --plaud-filter require watch")

    snapshot_kind = "services" if args.services else "interfaces" if args.interfaces else None
    current = read_snapshot(snapshot_kind)
    if args.action == "before":
        payload = {snapshot_kind: dict(current)} if snapshot_kind else dict(current)
        with args.baseline.open("x") as out:
            json.dump(payload, out)
        labels = {"services": "USB service baseline", "interfaces": "USB interface baseline"}
        print(f"{labels.get(snapshot_kind, 'USB baseline')}: {sum(current.values())}")
    else:
        saved = json.loads(args.baseline.read_text())
        saved_kind = next((key for key in ("services", "interfaces") if key in saved), None)
        if saved_kind != snapshot_kind:
            sys.exit("Zopakuj stejný režim jako při pořizování výchozího snímku.")
        counts = saved[saved_kind] if saved_kind else saved
        print(json.dumps(diff(collections.Counter(counts), current), sort_keys=True))


if __name__ == "__main__":
    sys.exit(main())
