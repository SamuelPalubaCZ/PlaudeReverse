"""Verify grouping and redaction using synthetic macOS IORegistry data."""
import importlib.util
import io
import json
from pathlib import Path
import plistlib
import subprocess
from unittest.mock import patch

path = Path(__file__).resolve().parents[1] / "usb_mac.py"
spec = importlib.util.spec_from_file_location("usb_mac", path)
usb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(usb)


def interface(index, cls, subcls=0, protocol=0):
    return {
        "IORegistryEntryID": 100 + index,
        "bInterfaceNumber": index,
        "bInterfaceClass": cls,
        "bInterfaceSubClass": subcls,
        "bInterfaceProtocol": protocol,
        "bConfigurationValue": 1,
        "bAlternateSetting": 0,
        "USB Product Name": "private name",
    }


audio = interface(0, 1, 1)
cdc = interface(1, 2, 2, 1)
data = interface(2, 10)
storage = interface(3, 8, 6, 80)
original = {
    "idVendor": 0x1234,
    "idProduct": 0x5678,
    "bDeviceClass": 0,
    "USB Serial Number": "hidden serial",
    "IORegistryEntryChildren": [audio, cdc, data, audio],
}
nested = {
    "idVendor": 0xF123,
    "idProduct": 0x4321,
    "bDeviceClass": 0,
    "IORegistryEntryChildren": [storage],
}
before = usb.interface_snapshot([original])
after = usb.interface_snapshot([
    {**original, "IORegistryEntryChildren": [audio, nested]}
])
assert sum(before.values()) == 3
assert "1234:5678 configuration=01 interface=01 alternate=00 class=02 subclass=02 protocol=01" in before
assert any(key.startswith("f123:4321 ") and "class=08" in key for key in after)
assert "private name" not in repr(after) and "hidden serial" not in repr(after)
assert sum(usb.diff(before, after)["plus"].values()) == 1
assert sum(usb.diff(before, after)["minus"].values()) == 2
assert usb.snapshot([original]) == {"1234:5678 class=00": 1}
print("PASS: composite audio, CDC control and CDC data are counted separately")
print("PASS: duplicate registry references are counted once; child device gets its own storage")
print("PASS: mode changes are detectable without serials or names; old snapshot remains compatible")

engine = {
    "IOObjectClass": "AppleUSBAudioEngine", "IORegistryEntryID": 701,
    "IOAudioEngineGlobalUniqueID": "private UID with serial",
}
serial = {
    "IOObjectClass": "IOSerialBSDClient", "IORegistryEntryID": 702,
    "IOCalloutDevice": "/dev/cu.usbmodemPRIVATE", "IODialinDevice": "/dev/tty.usbmodemPRIVATE",
}
volume = {"IOObjectClass": "IOMedia", "IORegistryEntryID": 703, "BSD Name": "disk10s1", "Whole": False}
media = {
    "IOObjectClass": "IOMedia", "IORegistryEntryID": 704, "BSD Name": "disk10", "Whole": True,
    "IORegistryEntryChildren": [volume],
}
composite = {
    **original,
    "IORegistryEntryChildren": [
        {**audio, "IORegistryEntryChildren": [engine, engine]},
        cdc,
        {**data, "IORegistryEntryChildren": [serial]},
    ],
}
services = usb.interface_snapshot([serial, composite], include_services=True)
assert sum(services.values()) == 6, services
assert any("class=01" in label and label.endswith("host_audio=engine") for label in services)
assert any("class=0a" in label and label.endswith("host_serial=callout") for label in services)
assert any("class=0a" in label and label.endswith("host_serial=dialin") for label in services)
assert len(usb.interface_snapshot([composite])) == 3
print("PASS: audio and both serial nodes are attributed to their own USB interfaces")

with_media = {
    **composite,
    "IORegistryEntryChildren": composite["IORegistryEntryChildren"] + [
        {**storage, "IORegistryEntryChildren": [media]},
        {**nested, "IORegistryEntryChildren": [{**engine, "IORegistryEntryID": 705}]},
    ],
}
current = usb.interface_snapshot([with_media], include_services=True)
new = usb.diff(services, current)
assert not new["minus"] and len(new["plus"]) == 4, new
assert any("class=08" in label and label.endswith("host_media=whole") for label in new["plus"])
assert any("class=08" in label and label.endswith("host_media=slice") for label in new["plus"])
assert new["plus"]["f123:4321 host_audio=engine"] == 1
assert all(private not in repr(current)
           for private in ("disk10", "PRIVATE", "hidden serial", "private name", "private UID"))
print("PASS: whole media and slices stay distinct; a nested device gets its own attribution")
print("PASS: BSD names, serial paths, audio UID and device strings are omitted")

aliases = {}
left = {
    **original,
    "IORegistryEntryID": 81000001,
    "USB Product Name": "Unrelated Realtek device",
    "IORegistryEntryChildren": [{**audio, "IORegistryEntryID": 81000002}],
}
right = {
    **original,
    "IORegistryEntryID": 82000001,
    "USB Product Name": "RealTek USB Audio Device",
    "locationID": 987654321,
    "IORegistryEntryChildren": [{**audio, "IORegistryEntryID": 82000002, "IORegistryEntryChildren": [engine]}],
}
watch_options = {"include_services": True, "include_device_properties": True, "device_aliases": aliases}
left_only = usb.interface_snapshot([left], **watch_options)
both = usb.interface_snapshot([left, right], **watch_options)
assert both == usb.interface_snapshot([right, left], **watch_options)
added = usb.diff(left_only, both)["plus"]
assert len(added) == 3 and all("instance=2" in key for key in added)
assert any(key.endswith("product=realtek_usb_audio_device") for key in added)
assert any(key.endswith("host_audio=engine") for key in added)
assert all(private not in repr(both) for private in (
    "Unrelated Realtek device", "hidden serial", "987654321", "81000001", "82000001",
))
print("PASS: identical VID/PID devices retain separate aliases through reordering; only the known product marker appears")

replacement = {**left, "IORegistryEntryID": 83000001}
replaced = usb.diff(both, usb.interface_snapshot([replacement, right], **watch_options))
assert all("instance=1" in key for key in replaced["minus"])
assert all("instance=3" in key for key in replaced["plus"])
assert all(replaced.values())
print("PASS: removal and replacement of a same-VID/PID device remains visible with unchanged class counts")


vendor = interface(4, 0xff, 0xff, 0xff)
near_match = interface(5, 0xff, 0xff, 0)
usb_candidates = [
    {**left, "bDeviceClass": 0xff, "bDeviceSubClass": 0xff, "bDeviceProtocol": 0xff},
    {**right, "IORegistryEntryChildren": [vendor, near_match, audio]},
]
filter_labels = [label for label in usb.interface_snapshot(
    usb_candidates, **watch_options, include_plaud_filter=True
) if "plaud_usb_filter=" in label]
assert filter_labels == [
    "1234:5678 instance=1 plaud_usb_filter=host_device type=ff/ff/ff",
    "1234:5678 instance=2 configuration=01 interface=04 alternate=00 class=ff "
    "subclass=ff protocol=ff plaud_usb_filter=host_interface",
]
assert not any("plaud_usb_filter=" in label for label in usb.interface_snapshot(usb_candidates, **watch_options))
print("PASS: optional Plaud filter labels exact FF/FF/FF host devices and interfaces separately")


clock = 0.0
samples = iter([
    services,
    OSError("private host path"),
    services,
    current,
    usb.interface_snapshot([], include_services=True),
])


def advance(seconds):
    global clock
    clock += seconds


def read():
    sample = next(samples)
    if isinstance(sample, Exception):
        raise sample
    return sample


log = io.StringIO()
with patch.object(usb.time, "monotonic", lambda: clock), patch.object(usb.time, "sleep", advance):
    assert usb.watch_snapshots(log, read, 1, 0.2) == (4, 1, 2)
events = [json.loads(line) for line in log.getvalue().splitlines()]
assert [item["event"] for item in events] == ["start", "baseline", "read_error", "change", "change", "end"]
assert events[3]["plus"] == new["plus"] and not events[3]["minus"]
assert events[4]["minus"] == current and not events[4]["plus"]
assert all(a["elapsed_ms"] <= b["elapsed_ms"] for a, b in zip(events, events[1:]))
assert "private host path" not in log.getvalue()
print("PASS: timeline records service changes and unplugging without fabricating a removal on read failure")


def slow_read():
    raise subprocess.TimeoutExpired("ioreg", 3)


clock = 0.0
failed = io.StringIO()
with patch.object(usb.time, "monotonic", lambda: clock), patch.object(usb.time, "sleep", advance):
    assert usb.watch_snapshots(failed, slow_read, 1, 0.5) == (0, 2, 0)
assert "baseline" not in failed.getvalue()
print("PASS: failed-only timeline has no successful baseline and can be identified in the summary")

with patch.object(usb.subprocess, "check_output", side_effect=[b"", plistlib.dumps([])]):
    assert not usb.read_snapshot("services")
with patch.object(usb.subprocess, "check_output", side_effect=[b"", plistlib.dumps([original])]):
    try:
        usb.read_snapshot("services")
    except ValueError:
        pass
    else:
        raise AssertionError("A contradictory USB device view was treated as empty")
print("PASS: missing IOService output is considered empty only after checking the USB plane")

link_only = {
    **original,
    "IORegistryEntryID": 900,
    "bcdUSB": 0x0200,
    "bcdDevice": 0x0100,
    "USBSpeed": 1,
    "Device Speed": "unexpected text",
    "IORegistryEntryChildren": [],
}
with patch.object(usb.subprocess, "check_output", return_value=plistlib.dumps([link_only, link_only])):
    first_link = usb.read_snapshot("watch")
    assert not usb.read_snapshot("services")
assert first_link == {
    "1234:5678 host_device bcdUSB=0x0200 bcdDevice=0x0100 bDeviceClass=0x0000 "
    "USBSpeed=0x0001 link_mbps=12": 1,
}
faster_link = {**link_only, "USBSpeed": 3, "Device Speed": 2}
second_link = usb.interface_snapshot([faster_link], include_services=True, include_device_properties=True)
assert sum(usb.diff(first_link, second_link)["plus"].values()) == 1
assert "Device_Speed=0x0002" in next(iter(second_link))
assert "link_mbps=480" in next(iter(second_link))
assert "hidden serial" not in repr(second_link) and "unexpected text" not in repr(first_link)
print("PASS: timeline sees a USB device without published interfaces and detects a raw link-speed change under the same VID/PID")

assert usb.link_speed_label({"USBSpeed": 2}) == "link_mbps=1.5"
assert usb.link_speed_label({"Device Speed": 2}) == "link_mbps=480"
assert usb.link_speed_label({"USBSpeed": 2, "Device Speed": 2}) == "link_mbps=conflict"
assert usb.link_speed_label({"USBSpeed": 7, "bcdUSB": 0x0320}) == "link_mbps=unknown"
assert usb.link_speed_label({"bcdUSB": 0x0200}) == "link_mbps=unknown"
assert usb.link_speed_label({"USBSpeed": 6, "Device Speed": 5}) == "link_mbps=20000"
print("PASS: host and legacy speed codes are mapped independently; conflicting, unknown and descriptor-only values stay explicit")
