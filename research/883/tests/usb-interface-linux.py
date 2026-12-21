"""Exercise the CLI against a synthetic Linux sysfs topology, including symlinks."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


cli = Path(__file__).resolve().parents[1] / "usb_linux.py"


def files(path, **entries):
    path.mkdir(parents=True, exist_ok=True)
    for name, value in entries.items():
        (path / name).write_text(value + "\n")


with tempfile.TemporaryDirectory() as work:
    root = Path(work)
    bus = root / "bus/usb/devices"
    bus.mkdir(parents=True)
    baseline = root / "baseline.json"

    def run(action, *extra):
        return subprocess.check_output(
            [sys.executable, str(cli), action, str(baseline), "--sysfs", str(root), *extra],
            text=True,
        )

    fixture = root / "devices/usb1/1-2"
    audio = fixture / "1-2:1.0"
    cdc = fixture / "1-2:1.1"
    storage = fixture / "1-2:1.2"
    files(fixture, idVendor="1234", idProduct="abcd", speed="12", bDeviceClass="00",
          serial="SYNTHETIC-PRIVATE", product="RealTek USB Audio Device")
    files(audio, bInterfaceNumber="00", bInterfaceClass="01", bInterfaceSubClass="02",
          bInterfaceProtocol="00", bAlternateSetting=" 1")
    files(cdc, bInterfaceNumber="01", bInterfaceClass="02", bInterfaceSubClass="02",
          bInterfaceProtocol="01", bAlternateSetting=" 0")
    files(audio / "ep_81", bEndpointAddress="81", direction="in", type="Isoc")
    files(cdc / "ep_02", bEndpointAddress="02", direction="out", type="Bulk")
    tty = root / "class/tty/ttyACM4"
    tty.mkdir(parents=True)
    (tty / "device").symlink_to(cdc)
    (cdc / "driver").symlink_to(root / "bus/usb/drivers/cdc_acm")
    (audio / "driver").symlink_to(root / "bus/usb/drivers/snd-usb-audio")
    for name in ("pcmC4D0c", "pcmC4D0p"):
        node = audio / "sound/card4" / name
        node.mkdir(parents=True)
        sound = root / "class/sound"
        sound.mkdir(exist_ok=True)
        (sound / name).symlink_to(node)
    internal_pcm = root / "devices/virtual/sound/pcmC0D0p"
    internal_pcm.mkdir(parents=True)
    (root / "class/sound/pcmC0D0p").symlink_to(internal_pcm)
    internal_disk = root / "devices/virtual/block/loop0"
    internal_disk.mkdir(parents=True)
    block = root / "class/block"
    block.mkdir()
    (block / "loop0").symlink_to(internal_disk)

    run("before")
    for path in (fixture, audio, cdc):
        (bus / path.name).symlink_to(path)
    connected = run("compare")
    diff = json.loads(connected)
    assert not diff["minus"] and len(diff["plus"]) == 10, diff
    assert any("alternate=1 type=01/02/00 endpoint=81 direction=in transfer=isoc"
               in key for key in diff["plus"]), diff
    assert any("alternate=0 type=02/02/01 endpoint=02 direction=out transfer=bulk"
               in key for key in diff["plus"]), diff
    assert any("type=02/02/01 host_tty=ttyACM4" in key for key in diff["plus"]), diff
    assert any("type=02/02/01 driver=cdc_acm" in key for key in diff["plus"]), diff
    assert any("type=01/02/00 host_pcm=pcmC4D0c stream=capture" in key for key in diff["plus"]), diff
    assert any("type=01/02/00 host_pcm=pcmC4D0p stream=playback" in key for key in diff["plus"]), diff
    assert "pcmC0D0p" not in connected and "host_block" not in connected
    assert "SYNTHETIC-PRIVATE" not in connected and "RealTek" not in connected
    print("PASS Composite descriptor, speed, endpoint direction and host tty belong to the correct interface")
    print("PASS USB capture and playback appear without any block device; unrelated virtual PCM is excluded")
    print("PASS Product label and device serial are omitted")

    run("before")
    files(storage, bInterfaceNumber="02", bInterfaceClass="08", bInterfaceSubClass="06",
          bInterfaceProtocol="50", bAlternateSetting="0")
    disk = storage / "host7/target7:0:0/7:0:0:0/block/sdb"
    files(disk / "sdb1", partition="1")
    (block / "sdb").symlink_to(disk)
    (block / "sdb1").symlink_to(disk / "sdb1")
    (storage / "driver").symlink_to(root / "bus/usb/drivers/usb-storage")
    (bus / storage.name).symlink_to(storage)
    storage_diff = json.loads(run("compare"))
    assert not storage_diff["minus"] and len(storage_diff["plus"]) == 4, storage_diff
    assert any("type=08/06/50 host_block=sdb role=disk" in key for key in storage_diff["plus"])
    assert any("type=08/06/50 host_block=sdb1 role=partition" in key for key in storage_diff["plus"])
    assert all("loop0" not in key for key in storage_diff["plus"])
    print("PASS Disk and partition belong to mass storage interface; virtual disk is excluded")

    def configuration(number, count, *descriptors):
        body = b"".join(bytes.fromhex(value) for value in descriptors)
        total = (9 + len(body)).to_bytes(2, "little")
        return bytes([9, 2]) + total + bytes([count, number, 0, 0x80, 50]) + body

    raw = bytes.fromhex("12 01 00 02 ef 02 01 40 34 12 cd ab 00 01 01 02 03 02")
    raw += configuration(
        1, 4,
        "08 0b 00 02 01 00 20 00", "09 04 00 00 00 01 01 20 00",
        "05 24 06 00 01",  # Subtype 06 has a different meaning within Audio.
        "09 04 01 00 00 01 02 20 00", "09 04 01 01 01 01 02 20 00",
        "07 05 81 01 40 00 01", "08 0b 02 02 02 02 01 00",
        "09 04 02 00 00 02 02 01 00", "05 24 06 02 03",
        "09 04 03 00 00 0a 00 00 00",
    )
    raw += configuration(2, 1, "09 04 02 00 02 08 06 50 00",
                         "07 05 82 02 40 00 00", "07 05 02 02 40 00 00")
    run("before", "--groups")
    (fixture / "descriptors").write_bytes(raw)
    mixed_diff = json.loads(run("compare", "--groups"))
    assert len(mixed_diff["plus"]) == 3, mixed_diff
    expected_groups = (
        "config=1 IAD first=00 count=2 type=01/00/20",
        "config=1 IAD first=02 count=2 type=02/02/01",
        "config=1 CDC-union control=02 members=03",
    )
    assert all(any(value in key for key in mixed_diff["plus"]) for value in expected_groups)
    assert any("groups=unavailable" in key for key in mixed_diff["minus"])
    print("PASS Audio and CDC have separate IAD groups; alternate settings and the next configuration stay separate")
    print("PASS Only subtype 06 on the Communication interface is treated as a CDC Union")

    (fixture / "descriptors").write_bytes(raw[:-1])
    damaged = json.loads(run("compare", "--groups"))
    assert len(damaged["plus"]) == 1 and any("groups=invalid" in key for key in damaged["plus"])
    print("PASS A truncated configuration is reported without exposing partial groups")

    run("before", "--alternates")
    (fixture / "descriptors").write_bytes(raw)
    alternatives = json.loads(run("compare", "--alternates"))
    assert any("config=1 advertised_interface=01 alternate=0 type=01/02/20 declared_endpoints=0" in key
               for key in alternatives["plus"])
    assert any("config=1 advertised_interface=01 alternate=1 type=01/02/20 descriptor_endpoint=81 "
               "direction=in transfer=isoc attributes=0x01 max_packet_word=0x0040 interval_raw=1" in key
               for key in alternatives["plus"])
    assert any("config=2 advertised_interface=02 alternate=0 type=08/06/50 descriptor_endpoint=02 "
               "direction=out transfer=bulk" in key for key in alternatives["plus"])
    print("PASS Cached alternate zero has no endpoint; Audio ISO and storage Bulk remain tied to their configurations")

    run("before", "--alternates")
    malformed_endpoint = configuration(3, 1, "09 04 03 00 01 01 02 20 00", "06 05 81 01 40 00")
    (fixture / "descriptors").write_bytes(raw + malformed_endpoint)
    bad_alternative = json.loads(run("compare", "--alternates"))
    assert len(bad_alternative["plus"]) == 1 and any("descriptors=invalid" in key for key in bad_alternative["plus"])
    print("PASS A short endpoint is rejected without returning a partial advertised map")
    (fixture / "descriptors").write_bytes(raw)

    run("before", "--device-state")
    files(fixture, authorized="0", bConfigurationValue="")
    files(cdc, authorized="0")
    pending = json.loads(run("compare", "--device-state"))
    assert any("authorized=0 active_config=none max_power=?" in key for key in pending["plus"])
    assert any("authorized=? active_config=? max_power=?" in key for key in pending["minus"])
    assert any("type=02/02/01 interface_authorized=0" in key for key in pending["plus"])
    assert (fixture / "authorized").read_text() == "0\n"
    print("PASS Device and interface authorization are independent; an empty configuration differs from unknown")

    run("before", "--device-state", "--groups")
    files(fixture, authorized="1", bConfigurationValue=" 2", bMaxPower="100mA")
    switched = json.loads(run("compare", "--device-state", "--groups"))
    assert len(switched["plus"]) == len(switched["minus"]) == 1, switched
    assert any("authorized=1 active_config=2 max_power=100ma" in key for key in switched["plus"])
    assert (fixture / "bConfigurationValue").read_text() == " 2\n"
    for options in ((), ("--device-state",)):
        failed = subprocess.run([sys.executable, str(cli), "compare", str(baseline),
                                 "--sysfs", str(root), *options], capture_output=True, text=True)
        assert failed.returncode == 1 and "same --" in failed.stderr, failed
    print("PASS Configuration changes stay visible with the same VID/PID; mismatched capture options are rejected")

    run("before", "--plaud-filter")
    vendor = fixture / "1-2:1.3"
    files(vendor, bInterfaceNumber="03", bInterfaceClass="FF", bInterfaceSubClass="FF",
          bInterfaceProtocol="FF", bAlternateSetting="0")
    (bus / vendor.name).symlink_to(vendor)
    vendor_at_alt = configuration(3, 1, "09 04 03 00 00 ff ff 00 00",
                                  "09 04 03 01 00 ff ff ff 00")
    vendor_device_header = raw[:4] + bytes([255, 255, 255]) + raw[7:18]
    (fixture / "descriptors").write_bytes(vendor_device_header + raw[18:] + vendor_at_alt)
    files(fixture, bDeviceClass="ff", bDeviceSubClass="ff", bDeviceProtocol="ff")
    labels = [label for label in json.loads(run("compare", "--plaud-filter"))["plus"]
              if "plaud_usb_filter=" in label]
    assert len(labels) == 4, labels
    assert any(label.endswith("plaud_usb_filter=host_device type=ff/ff/ff") for label in labels)
    assert any("interface=03 alternate=0 type=ff/ff/ff plaud_usb_filter=host_interface" in label
               for label in labels)
    assert any(label.endswith("plaud_usb_filter=cached_device type=ff/ff/ff") for label in labels)
    assert any("config=3 advertised_interface=03 alternate=1 type=ff/ff/ff "
               "plaud_usb_filter=cached_interface" in label for label in labels)
    mismatch = subprocess.run([sys.executable, str(cli), "compare", str(baseline),
                               "--sysfs", str(root)], capture_output=True, text=True)
    assert mismatch.returncode == 1 and "--plaud-filter" in mismatch.stderr
    (bus / vendor.name).unlink()
    files(fixture, bDeviceClass="00", bDeviceSubClass="00", bDeviceProtocol="00")
    print("PASS Exact FF/FF/FF matches distinguish host devices, interfaces and cached alternate settings")

    run("before")
    shutil.rmtree(fixture)
    disconnected = json.loads(run("compare"))
    assert not disconnected["plus"] and disconnected["minus"] == diff["plus"] | storage_diff["plus"], disconnected
    print("PASS Disconnect removes the same entries even when dangling sysfs links remain")
