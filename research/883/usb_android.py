#!/usr/bin/env python3
"""Read an AOSP-style USB service dump and emit only USB roles and numeric descriptors."""
import argparse
import json
from pathlib import Path
import re
import sys


def parse_dump(text):
    """Read the object and repeated-object syntax of DualDumpOutputStream."""
    header = "USB MANAGER STATE (dumpsys usb):"
    lines = iter(text.splitlines())
    if not any(line.strip() == header for line in lines):
        raise ValueError("unrecognized dumpsys format")
    if next(lines, "").strip() != "{":
        raise ValueError("missing USB service object")

    root = {}
    frames = [(root, "}")]
    for line in lines:
        token = line.strip()
        current, closing = frames[-1]
        if token == closing:
            frames.pop()
            if not frames:
                return root
            continue
        if isinstance(current, list):
            if token == "{":
                child = {}
                current.append(child)
                frames.append((child, "}"))
            continue

        key, equals, value = token.partition("=")
        if not equals or not re.fullmatch(r"[a-zA-Z0-9_]+", key):
            continue
        if value == "{":
            child = {}
            current[key] = child
            frames.append((child, "}"))
        elif value == "[":
            child = []
            current[key] = child
            frames.append((child, "]"))
        else:
            current[key] = value

    raise ValueError("truncated USB service object")


def objects(record, key):
    value = record.get(key, [])
    return [value] if isinstance(value, dict) else value if isinstance(value, list) else []


def integer(record, key, upper):
    value = record.get(key, "")
    if isinstance(value, str) and re.fullmatch(r"[0-9]{1,5}", value):
        number = int(value)
        if number <= upper:
            return number
    return None


def role(record, key, choices):
    value = record.get(key)
    return value if value in choices else None


def usb_class(record):
    values = [integer(record, key, 255) for key in ("class", "subclass", "protocol")]
    return "/".join("??" if value is None else f"{value:02x}" for value in values)


def interface_row(interface, configuration):
    endpoint_types = {0: "control", 1: "isochronous", 2: "bulk", 3: "interrupt"}
    endpoints = []
    for endpoint in objects(interface, "endpoints"):
        address = integer(endpoint, "address", 255)
        endpoints.append({
            "address": None if address is None else f"{address:02x}",
            "direction": {0: "out", 128: "in"}.get(integer(endpoint, "direction", 255)),
            "type": endpoint_types.get(integer(endpoint, "type", 3)),
            "max_packet_size": integer(endpoint, "max_packet_size", 65535),
        })
    class_code = usb_class(interface)
    return {
        "configuration": integer(configuration, "id", 255),
        "interface": integer(interface, "id", 255),
        "alternate": integer(interface, "alternate_settings", 255),
        "class": class_code,
        "matches_plaud_filter": class_code == "ff/ff/ff",
        "endpoints": endpoints,
    }


def snapshot(dump):
    host_manager = dump.get("host_manager")
    devices = []
    if isinstance(host_manager, dict):
        for device in objects(host_manager, "devices"):
            vendor = integer(device, "vendor_id", 65535)
            product = integer(device, "product_id", 65535)
            class_code = usb_class(device)
            devices.append({
                "vid_pid": None if vendor is None or product is None else f"{vendor:04x}:{product:04x}",
                "class": class_code,
                "matches_plaud_filter": class_code == "ff/ff/ff",
                "interfaces": [
                    interface_row(interface, config)
                    for config in objects(device, "configurations")
                    for interface in objects(config, "interfaces")
                ],
            })

    port_manager = dump.get("port_manager")
    ports = []
    if isinstance(port_manager, dict):
        for port in objects(port_manager, "usb_ports"):
            status = port.get("status", {})
            if not isinstance(status, dict):
                continue
            ports.append({
                "connected": {"true": True, "false": False}.get(status.get("connected")),
                "data_role": role(status, "data_role", ("host", "device", "none")),
                "power_role": role(status, "power_role", ("source", "sink", "none")),
            })
    return {
        "host_manager_present": isinstance(host_manager, dict),
        "port_manager_present": isinstance(port_manager, dict),
        "ports": sorted(ports, key=json.dumps),
        "host_devices": sorted(devices, key=json.dumps),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dump", nargs="?", type=Path, help="Use stdin when no file is specified")
    args = parser.parse_args()
    try:
        text = sys.stdin.read() if args.dump is None else args.dump.read_text()
        result = snapshot(parse_dump(text))
    except (OSError, ValueError):
        sys.exit("Cannot read a complete AOSP-style dumpsys usb text dump.")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
