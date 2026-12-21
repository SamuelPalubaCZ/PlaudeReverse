/** Test the published CLI's display of source metadata without an account. */
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";

const source = await readFile(process.argv[2], "utf8");
const chalk = new Proxy({}, { get: () => (value) => value });
const rows = [];
const serial = "883-SYNTHETIC";
const listing = { recordings: [{ name: "Fixture", file_id: "fixture", serial_number: serial }] };

function snippet(startMarker, endMarker, offset = 0) {
  const start = source.indexOf(startMarker, offset);
  const end = source.indexOf(endMarker, start);
  assert.ok(start >= 0 && end > start);
  return source.slice(start, end);
}

const formatter = snippet("var LIST_KEYS =", "// src/commands/recordings.ts");
const read = snippet("async function read(operation", "async function saveDownload(");
const readRecording = new Function(
  "chalk12", "getClient2", "process", "console",
  `${formatter}\n${read}\nreturn { read, formatRecordingsResult };`,
);
const client = () => ({ readV2: async () => listing });
const logger = { log: (value) => rows.push(value) };
const { read: readJson, formatRecordingsResult } = readRecording(chalk, client, { argv: ["--json"] }, logger);

const listTable = formatRecordingsResult(listing);
assert.match(listTable, /Fixture/);
assert.doesNotMatch(listTable, /883-SYNTHETIC|serial_number/i);
await readJson("list_recordings", {});
assert.deepEqual(JSON.parse(rows.at(-1)), listing);
console.log("PASS: fixed readable list columns omit a supplied serial, while raw JSON preserves it");

assert.match(formatRecordingsResult({ metadata: { serial_number: serial } }), /serial_number: 883-SYNTHETIC/);
assert.doesNotMatch(formatRecordingsResult({ metadata: { serial_number: null } }), /serial_number/);
console.log("PASS: readable detail shows a supplied scalar serial and skips null");

let file;
class FixtureCommand {
  description() { return this; }
  argument() { return this; }
  action(action) { this.run = action; return this; }
}
const detail = snippet("var getFileCommand =", "\n\n// src/commands/");
const portalCommand = new Function(
  "Command7", "getClient2", "requirePortalCommand", "ora5", "chalk8", "formatDuration", "console",
  `${detail}\nreturn getFileCommand;`,
)(
  FixtureCommand,
  () => ({ getFile: async (id) => { assert.equal(id, "fixture"); return file; } }),
  async () => {},
  () => ({ start: () => ({ stop() {} }) }),
  chalk,
  String,
  logger,
);
file = { id: "fixture", serial_number: serial };
await portalCommand.run("fixture");
assert.ok(rows.includes(`  serial_number: ${serial}`));
file = { id: "fixture" };
await portalCommand.run("fixture");
assert.ok(rows.includes("  serial_number: -"));
console.log("PASS: legacy file detail prints the supplied serial or a dash when missing");
