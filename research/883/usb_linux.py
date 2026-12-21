#!/usr/bin/env python3
"""Compare Linux USB descriptors without opening a device or recording serial numbers."""
import argparse
from collections import Counter
import json
from pathlib import Path
import re


def attribute(directory, name, pattern):
    try:
        value = (directory / name).read_text(encoding="ascii").strip()
    except (OSError, UnicodeError):
        return None
    return value.lower() if re.fullmatch(pattern, value) else None


def hex_byte(directory, name):
    return attribute(directory, name, r"[0-9a-fA-F]{2}")


def descriptor_details(data, *, include_groups, include_alternates, include_plaud_filter=False):
    """Return selected metadata from cached USB configuration descriptors."""
    if len(data) < 18 or data[0:2] != b"\x12\x01":
        raise ValueError("invalid USB device descriptor")

    details = []
    if include_plaud_filter and data[4:7] == b"\xff\xff\xff":
        details.append("plaud_usb_filter=cached_device type=ff/ff/ff")
    start = 18
    while start < len(data):
        if start + 9 > len(data) or data[start:start + 2] != b"\x09\x02":
            raise ValueError("invalid USB configuration header")
        end = start + int.from_bytes(data[start + 2:start + 4], "little")
        if not start + 9 <= end <= len(data):
            raise ValueError("invalid USB configuration length")

        config = data[start + 5]
        offset = start + 9
        is_communication = False
        interface = None
        while offset < end:
            length = data[offset]
            if length < 2 or offset + length > end:
                raise ValueError("invalid USB descriptor length")
            descriptor = data[offset:offset + length]
            kind = descriptor[1]
            if kind == 4:
                if length < 9:
                    raise ValueError("short USB interface descriptor")
                is_communication = descriptor[5] == 2
                number, alternate, endpoints = descriptor[2:5]
                code = "/".join(f"{value:02x}" for value in descriptor[5:8])
                interface = f"config={config} advertised_interface={number:02x} alternate={alternate} type={code}"
                if include_alternates:
                    details.append(f"{interface} declared_endpoints={endpoints}")
                if include_plaud_filter and code == "ff/ff/ff":
                    details.append(f"{interface} plaud_usb_filter=cached_interface")
            elif kind == 5 and include_alternates:
                if length < 7 or interface is None:
                    raise ValueError("invalid USB endpoint descriptor")
                address, attributes = descriptor[2:4]
                direction = "in" if address & 0x80 else "out"
                transfer = ("control", "isoc", "bulk", "interrupt")[attributes & 3]
                max_packet_word = int.from_bytes(descriptor[4:6], "little")
                details.append(f"{interface} descriptor_endpoint={address:02x} direction={direction} "
                               f"transfer={transfer} attributes=0x{attributes:02x} "
                               f"max_packet_word=0x{max_packet_word:04x} interval_raw={descriptor[6]}")
            elif kind == 11:
                if length < 8 or not descriptor[3] or descriptor[2] + descriptor[3] > 256:
                    raise ValueError("invalid USB interface association descriptor")
                first, count = descriptor[2:4]
                code = "/".join(f"{value:02x}" for value in descriptor[4:7])
                if include_groups:
                    details.append(f"config={config} IAD first={first:02x} count={count} type={code}")
                is_communication = False
                interface = None
            elif kind == 0x24 and is_communication and include_groups and descriptor[2:3] == b"\x06":
                if length < 5:
                    raise ValueError("short CDC Union descriptor")
                first, *members = descriptor[3:]
                targets = ",".join(f"{value:02x}" for value in members)
                details.append(f"config={config} CDC-union control={first:02x} members={targets}")
            offset += length
        start = end
    return details


def interface_nodes(sysfs):
    results = []
    classes = (
        ("tty", r"tty(?:ACM|USB)[0-9]+"),
        ("sound", r"pcmC[0-9]+D[0-9]+[cp]"),
        ("block", r"[a-zA-Z0-9_-]+"),
    )
    for kind, pattern in classes:
        for entry in (sysfs / "class" / kind).glob("*"):
            if not re.fullmatch(pattern, entry.name):
                continue
            try:
                # tty's device link identifies its upstream USB interface.
                topology = entry / "device" if kind == "tty" else entry
                path = topology.resolve(strict=True)
            except (OSError, RuntimeError):
                continue
            if kind == "sound":
                direction = "capture" if entry.name.endswith("c") else "playback"
                label = f"host_pcm={entry.name} stream={direction}"
            elif kind == "block":
                partition = attribute(path, "partition", r"[0-9]+")
                label = f"host_block={entry.name} role={'partition' if partition else 'disk'}"
            else:
                label = f"host_tty={entry.name}"
            results.append((path, label))
    return results


def snapshot(sysfs, include_groups=False, include_device_state=False, include_alternates=False,
             include_plaud_filter=False):
    devices = sysfs / "bus/usb/devices"
    if not devices.is_dir():
        raise ValueError(f"Linux USB sysfs directory is unavailable: {devices}")

    interfaces = {}
    usb_devices = {}
    for entry in devices.iterdir():
        if ":" in entry.name:
            device_name, _ = entry.name.split(":", 1)
            interfaces.setdefault(device_name, []).append(entry)
        else:
            vid = attribute(entry, "idVendor", r"[0-9a-fA-F]{4}")
            pid = attribute(entry, "idProduct", r"[0-9a-fA-F]{4}")
            if vid and pid:
                usb_devices[entry.name] = (entry, f"{vid}:{pid}")

    host_nodes = interface_nodes(sysfs)
    result = Counter()
    for name, (entry, vid_pid) in usb_devices.items():
        speed = attribute(entry, "speed", r"[0-9]+(?:\.[0-9]+)?") or "?"
        device_class = hex_byte(entry, "bDeviceClass") or "?"
        device_label = f"{vid_pid} speed={speed}Mb/s device_class={device_class}"
        result[device_label] += 1
        if include_plaud_filter and device_class == "ff" and all(
            hex_byte(entry, key) == "ff" for key in ("bDeviceSubClass", "bDeviceProtocol")
        ):
            result[f"{device_label} plaud_usb_filter=host_device type=ff/ff/ff"] += 1
        if include_device_state:
            authorized = attribute(entry, "authorized", r"[01]") or "?"
            config = attribute(entry, "bConfigurationValue", r"[0-9]{0,3}")
            if config == "":
                config = "none"
            elif config is None or int(config) > 255:
                config = "?"
            power = attribute(entry, "bMaxPower", r"[0-9]{1,5}mA") or "?"
            result[f"{device_label} authorized={authorized} active_config={config} max_power={power}"] += 1
        if include_groups or include_alternates or include_plaud_filter:
            diagnostic = "descriptors" if include_alternates or include_plaud_filter else "groups"
            try:
                details = descriptor_details((entry / "descriptors").read_bytes(),
                                             include_groups=include_groups, include_alternates=include_alternates,
                                             include_plaud_filter=include_plaud_filter)
            except OSError:
                details = [f"{diagnostic}=unavailable"]
            except ValueError:
                details = [f"{diagnostic}=invalid"]
            for detail in details:
                result[f"{device_label} {detail}"] += 1
        for interface in interfaces.get(name, []):
            interface_number = hex_byte(interface, "bInterfaceNumber")
            if interface_number is None:
                continue
            type_fields = (
                hex_byte(interface, "bInterfaceClass"),
                hex_byte(interface, "bInterfaceSubClass"),
                hex_byte(interface, "bInterfaceProtocol"),
            )
            usb_type = "/".join(value or "?" for value in type_fields)
            alternate = attribute(interface, "bAlternateSetting", r"[0-9]{1,3}") or "?"
            label = f"{device_label} interface={interface_number} alternate={alternate} type={usb_type}"
            result[label] += 1
            if include_plaud_filter and usb_type == "ff/ff/ff":
                result[f"{label} plaud_usb_filter=host_interface"] += 1
            if include_device_state:
                authorized = attribute(interface, "authorized", r"[01]") or "?"
                result[f"{label} interface_authorized={authorized}"] += 1
            try:
                driver = (interface / "driver").readlink().name
            except OSError:
                driver = None
            if driver:
                result[f"{label} driver={driver}"] += 1

            for endpoint in interface.glob("ep_*"):
                address = hex_byte(endpoint, "bEndpointAddress")
                if address is None:
                    continue
                direction = attribute(endpoint, "direction", r"in|out|both") or "?"
                transfer = attribute(endpoint, "type", r"Control|Isoc|Bulk|Interrupt") or "?"
                result[f"{label} endpoint={address} direction={direction} transfer={transfer}"] += 1

            interface_path = interface.resolve()
            for node_path, node_label in host_nodes:
                if node_path == interface_path or interface_path in node_path.parents:
                    result[f"{label} {node_label}"] += 1
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("before", "compare"))
    parser.add_argument("baseline", type=Path)
    parser.add_argument("--sysfs", type=Path, default=Path("/sys"), help="Linux sysfs root")
    parser.add_argument("--groups", action="store_true", help="include interface associations and CDC unions")
    parser.add_argument("--device-state", action="store_true",
                        help="include host authorization flags and the current USB configuration")
    parser.add_argument("--alternates", action="store_true",
                        help="include alternate settings and endpoint descriptors from all cached configurations")
    parser.add_argument("--plaud-filter", action="store_true",
                        help="report exact FF/FF/FF matches in host and cached descriptors")
    args = parser.parse_args()
    try:
        current = snapshot(args.sysfs, include_groups=args.groups, include_device_state=args.device_state,
                           include_alternates=args.alternates, include_plaud_filter=args.plaud_filter)
        stored_options = args.device_state or args.alternates or args.plaud_filter
        if args.action == "before":
            payload = ({"device_state": args.device_state, "alternates": args.alternates,
                        "groups": args.groups, "counts": current}
                       if stored_options else current)
            if args.plaud_filter:
                payload["plaud_filter"] = True
            args.baseline.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n")
        else:
            saved = json.loads(args.baseline.read_text())
            if not isinstance(saved, dict):
                raise ValueError("invalid USB baseline")
            if args.device_state != (saved.get("device_state") is True):
                raise ValueError("use the same --device-state option as for the baseline")
            if args.alternates != (saved.get("alternates") is True):
                raise ValueError("use the same --alternates option as for the baseline")
            if args.plaud_filter != (saved.get("plaud_filter") is True):
                raise ValueError("use the same --plaud-filter option as for the baseline")
            if stored_options:
                if saved["groups"] != args.groups:
                    raise ValueError("use the same --groups option as for the baseline")
                saved = saved["counts"]
            baseline = Counter(saved)
            print(json.dumps({"plus": current - baseline, "minus": baseline - current}, indent=2, sort_keys=True))
    except (OSError, ValueError, TypeError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
