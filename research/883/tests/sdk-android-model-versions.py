#!/usr/bin/env python3
"""Exercise the public Android SDK model lookup without using BLE or accounts."""
import argparse
from hashlib import sha256
from pathlib import Path
import subprocess
import tempfile
from urllib.request import urlopen
from zipfile import ZipFile

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("java", type=Path, help="Java 17 executable")
parser.add_argument("stdlib", type=Path, help="Kotlin runtime jar")
parser.add_argument("android_jar", type=Path, help="Android SDK android.jar")
args = parser.parse_args()
revisions = {
    "1.1.8": "d532d5a4ddff3714bc153f51467589cfd6b12f4c",
    "1.1.9": "31a6ba0712e498036f7d4271ac27eac0c2e4869d",
    "1.1.10": "bdd0f1fe74547b8bb5ea1ff88e8ea3faab06a405",
}
sample = """
import sdk.PlaudDeviceModel;
import sdk.PlaudDeviceAgent;

public class ModelProbe {
    public static void main(String[] args) {
        for (String prefix : new String[] {"881", "882", "883"}) {
            String serial = prefix + "000123456";
            System.out.printf("%s: model=%s, supported=%s%n", prefix,
                PlaudDeviceModel.Companion.fromSerialNumber(serial),
                PlaudDeviceAgent.isSupportedDevice(serial));
        }
    }
}
"""

with tempfile.TemporaryDirectory(prefix="plaud-model-versions-") as directory:
    tmp = Path(directory)
    source = tmp / "ModelProbe.java"
    source.write_text(sample)
    for version, revision in revisions.items():
        aar = tmp / f"sdk-{version}.aar"
        url = f"https://raw.githubusercontent.com/Plaud-AI/plaud-sdk-public/{revision}/sdk/android/plaud-sdk.aar"
        with urlopen(url, timeout=30) as response:
            aar.write_bytes(response.read())
        print(f"v{version} {revision} SHA-256 {sha256(aar.read_bytes()).hexdigest()}", flush=True)
        with ZipFile(aar) as package:
            classes = tmp / f"classes-{version}.jar"
            classes.write_bytes(package.read("classes.jar"))
        with ZipFile(classes) as package:
            if "sdk/PlaudDeviceModel.class" not in package.namelist():
                print("  No sdk.PlaudDeviceModel in this SDK; the public model probe does not apply.", flush=True)
                continue
        classpath = ":".join(map(str, (classes, args.stdlib, args.android_jar)))
        subprocess.run([str(args.java), "-cp", classpath, str(source)], check=True)
