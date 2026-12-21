"""Check the Windows USB snapshot over synthetic PnP data, without Windows hardware."""
import importlib.util
import json
from pathlib import Path

path = Path(__file__).resolve().parents[1] / "usb_windows.py"
spec = importlib.util.spec_from_file_location("usb_windows", path)
usb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(usb)


def item(instance, parent=None, cls="USB", service=None, problem=0, name="Synthetic product name"):
    return {"id": instance, "parent": parent, "class": cls, "service": service,
            "problem": problem, "name": name}


hub = r"USB\VID_FFFF&PID_0001\PRIVATE-HUB"
first = r"USB\VID_1234&PID_ABCD\PRIVATE-UNIT-1"
second = r"USB\VID_1234&PID_ABCD\PRIVATE-UNIT-2"
audio = r"USB\VID_1234&PID_ABCD&MI_00\PRIVATE-AUDIO"
serial = r"USB\VID_1234&PID_ABCD&MI_02\PRIVATE-SERIAL"
storage = r"USB\VID_1234&PID_ABCD&MI_03\PRIVATE-STORAGE"
base = [item(hub, service="hub-private"), item(first, hub, service="usbccgp"),
        item(second, hub, service="usbccgp"),
        item(audio, first.lower(), "MEDIA", "usbaudio2"),
        item(serial, first, "Ports", "usbser", name="Synthetic serial (COM12)"),
        item(storage, second, "USB", "USBSTOR"),
        item(r"USBSTOR\DISK\PRIVATE-DISK", storage, "DiskDrive", "disk"),
        item(r"SWD\MMDEVAPI\PRIVATE-ENDPOINT", audio, "AudioEndpoint"),
        item(r"SCSI\DISK\PRIVATE-INTERNAL", r"PCI\INTERNAL", "DiskDrive", "disk")]

snapshot = usb.snapshot(base)
assert len(snapshot) == 3 and sum(snapshot.values()) == 3
first_group = next(key for key in snapshot if "port=COM12" in key)
second_group = next(key for key in snapshot if "service=usbstor" in key)
assert "interface=00 class=media service=usbaudio2" in first_group
assert "interface=02 class=ports service=usbser" in first_group
assert "class=audioendpoint" in first_group and "class=diskdrive" not in first_group
assert "class=diskdrive service=disk" in second_group and "COM12" not in second_group
assert all("child" not in key for key in snapshot if key.startswith("ffff:0001"))
print("PASS Audio and COM share one USB parent; a disk on a second same-model device stays separate")

serialized = json.dumps(snapshot)
assert "PRIVATE" not in serialized and "Synthetic" not in serialized and "hub-private" not in serialized
assert sum("class=diskdrive" in key for key in snapshot) == 1
print("PASS Internal disk, raw PnP IDs, product names and unknown service names are excluded")

unmatched = base + [item(r"USB\VID_2222&PID_3333&MI_01\PRIVATE-ORPHAN", r"USB\MISSING"),
                    item(r"SWD\CYCLE1", r"SWD\CYCLE2"), item(r"SWD\CYCLE2", r"SWD\CYCLE1")]
assert usb.snapshot(unmatched) == snapshot
print("PASS Missing parents and cycles do not assign children to an unrelated USB device")

changed = [row | {"problem": 43} if row["id"] == audio else row for row in base]
changed_snapshot = usb.snapshot(changed)
assert len(changed_snapshot - snapshot) == 1 and len(snapshot - changed_snapshot) == 1
assert "problem=43" in next(iter(changed_snapshot - snapshot))
assert usb.snapshot(list(reversed(base))) == snapshot
print("PASS PnP problem-code changes alter only the owning device signature; order does not matter")

removed = [row for row in base if row["id"] not in (first, audio, serial, r"SWD\MMDEVAPI\PRIVATE-ENDPOINT")]
assert not (usb.snapshot(removed) - snapshot) and dict(snapshot - usb.snapshot(removed)) == {first_group: 1}
empty_twins = [item(first), item(second)]
assert sum(usb.snapshot(empty_twins).values()) == 2 and len(usb.snapshot(empty_twins)) == 1
print("PASS Detach removes one group's data; identical anonymous profiles preserve multiplicity")
