"""Feed AOSP-shaped fixtures through the public USB snapshot command."""
from pathlib import Path
import json
import subprocess
import sys

script = Path(__file__).resolve().parents[1] / "usb_android.py"
head = "USB MANAGER STATE (dumpsys usb):\n{\n"
singleton = head + """
host_manager={
  devices={
    name=/dev/bus/usb/001/991
    vendor_id=4660
    product_id=43981
    class=0
    subclass=0
    protocol=0
    serial_number=PRIVATE-SERIAL
    configurations={
      id=1
      interfaces=[
        {
          id=0
          alternate_settings=0
          class=255
          subclass=255
          protocol=255
          endpoints={
            address=129
            direction=128
            type=2
            max_packet_size=64
          }
        }
        {
          id=0
          alternate_settings=1
          class=1
          subclass=2
          protocol=0
        }
      ]
    }
  }
  connections={
    vendor_id=999
    product_id=999
  }
}
port_manager={
  usb_ports={
    port={
      id=PRIVATE-PORT
    }
    status={
      connected=true
      data_role=host
      power_role=sink
      role_combinations={
        data_role=device
        power_role=source
      }
    }
  }
}
device_manager={
  serial_number=PRIVATE-PHONE
  current_accessory={
    manufacturer=PRIVATE-MANUFACTURER
  }
}
}
"""
multiple = head + """
host_manager={
  devices=[
    {
      vendor_id=1
      product_id=3
      class=255
      subclass=255
      protocol=255
    }
    {
      vendor_id=1
      product_id=2
      class=1
      subclass=0
      protocol=0
    }
  ]
}
}
"""


def run(dump, expected=0):
    result = subprocess.run(
        [sys.executable, str(script)], input=dump, capture_output=True, text=True,
    )
    assert result.returncode == expected, result.stderr
    assert "PRIVATE" not in result.stdout + result.stderr
    return json.loads(result.stdout) if result.returncode == 0 else None


value = run(singleton)
assert value["ports"] == [{"connected": True, "data_role": "host", "power_role": "sink"}]
device, = value["host_devices"]
assert device["vid_pid"] == "1234:abcd" and not device["matches_plaud_filter"]
first, second = device["interfaces"]
assert first["matches_plaud_filter"] and first["configuration"] == 1
assert first["endpoints"] == [{"address": "81", "direction": "in", "type": "bulk", "max_packet_size": 64}]
assert second["alternate"] == 1 and second["class"] == "01/02/00"
print("PASS: live host descriptor, two alternates, cached endpoint, active port role, no private fields")

value = run(multiple)
assert [device["vid_pid"] for device in value["host_devices"]] == ["0001:0002", "0001:0003"]
assert value["host_devices"][1]["matches_plaud_filter"]
assert value["port_manager_present"] is False
blank = run(head + "host_manager={\nnum_connects=0\n}\n}\n")
assert blank["host_manager_present"] and blank["host_devices"] == []
assert run(head + "}\n")["host_manager_present"] is False
print("PASS: repeated devices, empty host list, absent manager and separate device match")

run(singleton.rstrip()[:-1], 1)
run("USB Manager State:\n  USB Host State:\n", 1)
print("PASS: rejects truncated and unsupported legacy output instead of claiming no USB device")
