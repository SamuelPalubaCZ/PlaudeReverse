#!/usr/bin/env python3
"""Replay synthetic SDK notifications through the upstream React Native and Capacitor demo listeners."""
import argparse
import json
from pathlib import Path
import re
import subprocess

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("sources", type=Path, help="directory containing the pinned Plaud-AI trees")
org = parser.parse_args().sources / "Plaud-AI"
paths = {
    "React Native": org / "embedded-react-native/react-native-demo/src/app/index.tsx",
    "Capacitor": org / "embedded-capacitor/nextjs-demo/app/page.tsx",
}
events = ("recordStart", "recordStop", "recordPause", "recordResume")
listeners = {}
for platform, path in paths.items():
    source = path.read_text()
    listeners[platform] = {}
    for event in events:
        start = re.search(rf"PlaudSdk\.addListener\(['\"]{event}['\"], (.*? => \{{)", source)
        if not start:
            raise ValueError(f"{platform}: missing {event}")
        end = source.index("\n" + " " * (8 if platform == "Capacitor" else 6) + "}),", start.end())
        listeners[platform][event] = source[start.start(1):end] + "\n}"

test = r"""
const assert = require("node:assert/strict");
const platforms = JSON.parse(process.argv[1]);

for (const [platform, listeners] of Object.entries(platforms)) {
  let live = false;
  let label = "";
  let refreshes = 0;
  const setIsLive = value => { live = value; };
  const setRecording = value => { label = value; };
  const PlaudSdk = { getFileList: async () => { refreshes++; } };
  const console = { log() {} };
  const handler = event => eval("(" + listeners[event] + ")");
  const newer = { sessionId: 102, status: 0, scene: 1 };

  handler("recordStart")({ ...newer, status: 1 });
  assert.equal(live, true);
  assert.match(label, /session 102/);

  handler("recordPause")(newer);
  assert.equal(live, false);
  handler("recordResume")({ ...newer, status: 3 });
  assert.equal(live, true);
  assert.match(label, /session 102/);

  handler("recordStart")(newer);
  handler("recordStop")({ sessionId: 101, fileExist: false, fileSize: 0 });
  assert.equal(live, false);
  assert.match(label, /session 101/);
  assert.equal(label.includes("(no file)"), platform === "Capacitor");
  assert.equal(refreshes, 1);

  process.stdout.write(platform + ": rejected start/resume display as recording; "
    + "old stop clears newer display; list refreshes even without a saved file\n");
}
"""
subprocess.run(["node", "-e", test, json.dumps(listeners)], check=True)
