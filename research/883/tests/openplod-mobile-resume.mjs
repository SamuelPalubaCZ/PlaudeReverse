/** Run OpenPlod's actual mobile uploader with a restarted localhost vault. */
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { readFile } from "node:fs/promises";
import { join } from "node:path";
import { pathToFileURL } from "node:url";

const [repo, base, file, transferId, offsetArgument] = process.argv.slice(2);
assert.equal(new URL(base).hostname, "127.0.0.1");
const { uploadResumable } = await import(pathToFileURL(join(repo, "web/src/lib/mobile-upload.ts")));
const input = await readFile(file);
const blob = new Blob([input]);
const fingerprint = createHash("sha256").update(input).digest("hex");
const offset = Number(offsetArgument);
const requests = [];
let loseResponse = true;
const progress = [];
const metadata = {
  sourceProvider: "plaud", sourceRecordingId: "simulated-883-clip",
  recordedAt: "2026-12-20T08:00:00Z", durationMs: 2000,
};
const request = async (path, init) => {
  const headers = new Headers(init.headers);
  headers.set("X-OpenPlod-Token", process.env.OPENPLOD_TEST_TOKEN);
  const response = await fetch(`${base}/api${path}`, { ...init, headers });
  const method = init.method;
  requests.push({ method, path, status: response.status, range: headers.get("Content-Range") });
  if (method === "PUT" && loseResponse) {
    assert.equal(response.status, 200);
    loseResponse = false;
    await response.arrayBuffer();
    throw new Error("simulate lost acknowledgement after a committed chunk");
  }
  return response;
};
const options = {
  request, chunkBytes: offset, wait: async () => {},
  onProgress: (sent) => progress.push(sent),
  onTransfer(id, actualFingerprint) {
    assert.equal(id, transferId);
    assert.equal(actualFingerprint, fingerprint);
  },
};

const ack = await uploadResumable(blob, "clip.wav", metadata, options);
assert.equal(progress[0], offset);
assert.equal(progress.at(-1), blob.size);
assert.equal(ack.fingerprint, fingerprint);
assert.equal(ack.transferId, transferId);
const writes = requests.filter(req => req.method === "PUT");
assert.match(writes[0].range, new RegExp(`^bytes ${offset}-`));
assert.equal(writes.length, Math.ceil(blob.size / offset) - 1);
assert.ok(requests.some(req => req.method === "GET" && req.path.endsWith(transferId)));
console.error("PASS: real mobile uploader resumes where the restarted server last committed");
console.error("PASS: lost chunk acknowledgement triggers offset refresh without retransmitting bytes");

requests.length = 0;
const repeated = await uploadResumable(blob, "clip.wav", metadata, options);
assert.deepEqual(repeated, ack);
assert.deepEqual(requests.map(req => req.method), ["POST", "POST"]);
console.error("PASS: a new mobile upload attempt reuses acknowledgement with no new chunks or duplicate item");
console.log(JSON.stringify({ recordingId: ack.recordingId }));
