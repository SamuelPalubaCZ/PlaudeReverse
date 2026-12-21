#!/usr/bin/env python3
"""Measure the published Capacitor byte conversion locally against a streamed copy."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import tempfile

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("capacitor", type=Path)
args = parser.parse_args()
source = (args.capacitor / "nextjs-demo/lib/plaud-sdk.ts").read_text()
start = source.index("export async function readExportedFile(")
end = source.index("\n}", start) + len("\n}")
helper = source[start:end].replace("(path: string): Promise<ArrayBuffer>", "(path)")

harness = r"""
import fs from "node:fs";
import { pipeline } from "node:stream/promises";
import process from "node:process";

let base64Length;
const PlaudSdk = {
  async readFile({ path }) {
    const data = await fs.promises.readFile(path, "base64");
    base64Length = data.length;
    return { data };
  },
};

HELPER

const [mode, input, output] = process.argv.slice(2);
if (mode === "bridge") {
  const bytes = await readExportedFile(input);
  await fs.promises.writeFile(output, Buffer.from(bytes));
} else if (mode === "stream") {
  await pipeline(fs.createReadStream(input), fs.createWriteStream(output));
} else {
  throw new Error("unknown mode");
}
console.log(JSON.stringify({ base64Length, maxRssKiB: process.resourceUsage().maxRSS }));
"""


def digest(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").digest()


with tempfile.TemporaryDirectory(prefix="plaud-capacitor-memory-") as directory:
    tmp = Path(directory)
    source = tmp / "probe.mjs"
    source.write_text(harness.replace("HELPER", helper))
    target = tmp / "output.dat"
    fixture = tmp / "input.dat"
    for size in (1, 16 * 1024**2, 100 * 1024**2):
        with fixture.open("wb") as file:
            file.truncate(size)
            file.seek(size - 1)
            file.write(b"A")
        original = digest(fixture)
        for mode in ("stream", "bridge"):
            result = json.loads(subprocess.check_output(
                ["node", str(source), mode, str(fixture), str(target)], text=True))
            assert target.stat().st_size == size and digest(target) == original
            if mode == "bridge":
                assert result["base64Length"] == 4 * ((size + 2) // 3)
            print(f"{mode}: input={size} bytes, base64={result.get('base64Length', '-')}, "
                  f"max_rss={result['maxRssKiB'] / 1024:.1f} MiB, identical output")
