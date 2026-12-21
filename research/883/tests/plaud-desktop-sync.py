#!/usr/bin/env python3
"""Exercise selected library reconciliation and upload states from Plaud Desktop."""
import argparse
import json
from pathlib import Path
import struct
import subprocess

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("app", type=Path)
args = parser.parse_args()
asar = args.app / "Contents/Resources/app.asar"

with asar.open("rb") as archive:
    _, header_size, _, json_size = struct.unpack("<4I", archive.read(16))
    tree = json.loads(archive.read(json_size))
    chunks = tree["files"]["out"]["files"]["main"]["files"]["chunks"]["files"]

    def module(prefix):
        name = next(name for name in chunks if name.startswith(prefix + "-"))
        location = chunks[name]
        archive.seek(8 + header_size + int(location["offset"]))
        return archive.read(location["size"]).decode()

    nodes = module("nodeOutboxService")
    rows = module("rowSyncStateService")
    resolver = module("syncStateResolver")

assert 'SYNC_CONFLICTS_FOLDER_NAME = "Conflict File"' in nodes


def section(source, start, end):
    return source[source.index(start):source.index(end)]


parts = [
    section(nodes, "function findCycleBreakTargets(", "async function buildParentMapWithAncestors("),
    section(nodes, "function layerizeByParentDependency(", "async function drainDirtyNodes("),
    section(rows, "const AWAITING_ACK_TIMEOUT_MS", "async function retryRowUpload("),
    section(resolver, "async function resolveSyncStates(", "exports.resolveSyncStates"),
]

harness = """
const assert = require("node:assert/strict");
const stateValues = new Map(), pendingTimers = new Map(), cloudless = new Set(["sample"]);
const states = { rowSyncStatesAtom: "rows", hasActiveUploadAtom: "active" };
const logger = {
  BACKEND_ROOT_PARENT_ID: "root",
  stateManager: { get: key => stateValues.get(key) ?? {}, set: (key, value) => stateValues.set(key, value) },
  queryCloudlessAudioFileIds: async ids => new Set(ids.filter(id => cloudless.has(id))),
};
const fsInvalidationBridge = { notifyUploadResultInvalidation: () => {} };
const log = { warn: () => {} };
const rowSyncStateService = { snapshotRowLedger };
let timerId = 0;
const setTimeout = (fn, delay) => {
  pendingTimers.set(++timerId, { fn, delay });
  return timerId;
};
const clearTimeout = (id) => pendingTimers.delete(id);

MODULE_SECTIONS

const parents = new Map([["z", "a"], ["a", "z"], ["m", "m"], ["leaf", "a"], ["normal", "root"]]);
assert.deepEqual(findCycleBreakTargets(parents), ["a", "m"]);
console.log("PASS Folder graph repair chooses one deterministic node for each cycle");

const node = (node_id, parent_id, version_ms = 0) => ({ node_id, parent_id, version_ms });
const layers = layerizeByParentDependency([node("recording", "folder"), node("folder", "group"),
  node("group", "root"), node("existing", "root", 1)]);
assert.deepEqual(layers.map(items => items.map(item => item.node_id)),
  [["group", "existing"], ["folder"], ["recording"]]);
console.log("PASS Newly created parent folders are processed before their descendants");

(async () => {
  beginRowUpload("sample");
  reportRowProgress("sample", 1);
  assert.deepEqual((await resolveSyncStates(["sample"])).get("sample"), { kind: "uploading", progress: 99 });
  endRowUpload("sample", "ok");
  assert.deepEqual(snapshotRowLedger().get("sample"), { phase: "awaitingAck", progress: 99 });
  const timer = [...pendingTimers.values()][0];
  assert.equal(timer.delay, 60_000);
  timer.fn();
  assert.deepEqual((await resolveSyncStates(["sample"])).get("sample"), { kind: "failed" });
  console.log("PASS Even 100 percent sent is displayed at 99 until a separate cloud acknowledgment");

  cloudless.delete("sample");
  assert.equal((await resolveSyncStates(["sample"])).get("sample"), null);
  console.log("PASS A refreshed cloud record clears the upload indicator in the resolver");
})().catch(error => { console.error(error); process.exitCode = 1; });
"""

subprocess.run(["node", "-e", harness.replace("MODULE_SECTIONS", "\n".join(parts))], check=True)
