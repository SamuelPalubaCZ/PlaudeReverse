/** Exercise the official CLI 0.3.21 archive paths with no account or HTTP. */
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { lstat, mkdtemp, open, readFile, rm, unlink } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";

const source = await readFile(process.argv[2], "utf8");

function extract(name, next) {
  const start = source.indexOf(`function ${name}(`);
  const end = source.indexOf(next, start);
  assert.ok(start >= 0 && end > start);
  const statement = source.slice(start, end).trim();
  return name === "dropEmptyNextPage" ? statement : `async ${statement}`;
}

const implementation = [
  extract("safeDownloadFile", "// ../shared/dist/source-block.js"),
  extract("saveDownload", "async function paging("),
  extract("dropEmptyNextPage", 'recordingsCommand.command("list")'),
  extract("read", "async function saveDownload("),
].join("\n");
const emitted = [];
const errors = [];
const requests = [];
let nextPage;
let scenario;
let downloadRequests = 0;
const client = () => ({
  readV2: async (operation, args) => {
    requests.push([operation, args]);
    if (nextPage instanceof Error) throw nextPage;
    if (typeof nextPage === "function") return nextPage(args);
    return nextPage;
  },
});
const withSafeResponse = async (_url, _opts, read) => {
  downloadRequests++;
  if (scenario.httpStatus) throw Object.assign(new Error("synthetic HTTP response"), { status: scenario.httpStatus });
  const headers = new Headers(scenario.headers);
  const body = new ReadableStream({
    pull(controller) {
      if (scenario.parts.length) {
        controller.enqueue(Uint8Array.from(scenario.parts.shift()));
      } else if (scenario.error) {
        controller.error(new Error("synthetic transfer interruption"));
      } else {
        controller.close();
      }
    },
  });
  return read({ headers, body });
};
const injected = ["open", "lstat", "unlink", "withSafeResponse", "getClient2",
  "console", "invalid", "printError", "telemetryExit", "ExitCode", "isTimeoutError", "isNetworkError",
  "process", "formatRecordingsResult", "exitReadApiError"];
const cliProcess = { argv: [] };
const { safeDownloadFile, saveDownload, dropEmptyNextPage, read } = new Function(
  ...injected, `${implementation}\nreturn { safeDownloadFile, saveDownload, dropEmptyNextPage, read };`,
)(
  open, lstat, unlink, withSafeResponse, client,
  { log: (data) => emitted.push(JSON.parse(data)) },
  (msg) => errors.push(["INVALID_ARGS", msg]),
  (...error) => errors.push(error), () => {}, { ERROR: 1, TIMEOUT: 2, UNREACHABLE: 3 },
  () => false, () => false,
  cliProcess, JSON.stringify, (error) => { throw error; },
);

const directory = await mkdtemp(join(tmpdir(), "plaud-cli-writer-"));
try {
  const output = join(directory, "fixture.audio");
  const placeholder = "https://example.invalid/synthetic-link";
  scenario = { parts: [[1, 2], [3]], headers: { "Content-Length": "3" } };
  const manifest = {
    metadata: { file_type: "REC" },
    contents: [
      { object_id: "audio", content_type: "AUDIO", download_url: placeholder, download_available: true },
      { object_id: "notes", content_type: "MARKDOWN", download_available: false },
    ],
  };
  await saveDownload(manifest, "fixture", output);
  assert.deepEqual(await readFile(output), Buffer.from([1, 2, 3]));
  assert.equal(emitted[0].bytes, 3);
  assert.equal(emitted[0].object_id, "audio");
  assert.doesNotMatch(JSON.stringify(emitted), /synthetic-link/);
  console.log("PASS: selects one AUDIO object for REC and returns bytes without the download link");

  await saveDownload(manifest, "fixture", output);
  assert.equal(errors.at(-1)[0], "ALREADY_EXISTS");
  assert.deepEqual(await readFile(output), Buffer.from([1, 2, 3]));
  console.log("PASS: existing local archive file is never overwritten");

  const ambiguous = { ...manifest, contents: [...manifest.contents, { ...manifest.contents[0], object_id: "alt" }] };
  await saveDownload(ambiguous, "fixture", join(directory, "ambiguous.audio"));
  assert.equal(errors.at(-1)[0], "INVALID_ARGS");
  scenario = { parts: [[8]], headers: {} };
  await saveDownload(ambiguous, "fixture", join(directory, "explicit.audio"), "alt");
  assert.equal(emitted.at(-1).object_id, "alt");
  console.log("PASS: ambiguous audio requires an explicit object selection");

  const partial = join(directory, "partial.audio");
  scenario = { parts: [[6]], headers: {}, error: true };
  await assert.rejects(safeDownloadFile(placeholder, partial), /synthetic transfer interruption/);
  await assert.rejects(lstat(partial), { code: "ENOENT" });
  scenario = { parts: [[6, 7]], headers: {} };
  await assert.rejects(safeDownloadFile(placeholder, partial, { maxBytes: 1 }), /exceeds/);
  await assert.rejects(lstat(partial), { code: "ENOENT" });
  console.log("PASS: interrupted or oversized download cleans up its own partial file");

  const expired = join(directory, "expired.audio");
  for (const status of [401, 403, 404]) {
    scenario = { httpStatus: status };
    const before = downloadRequests;
    await saveDownload(manifest, "fixture", expired);
    assert.equal(downloadRequests, before + 1);
    assert.equal(errors.at(-1)[0], status === 404 ? "NOT_FOUND" : "DOWNLOAD_EXPIRED");
    await assert.rejects(lstat(expired), { code: "ENOENT" });
  }
  console.log("PASS: signed-link 401/403 and missing object 404 do not auto-retry or leave a local file");

  const short = join(directory, "short.audio");
  scenario = { parts: [[1, 2]], headers: { "Content-Length": "3" } };
  await saveDownload(manifest, "fixture", short);
  assert.equal(emitted.at(-1).bytes, 2);
  assert.deepEqual(await readFile(short), Buffer.from([1, 2]));
  console.log("OBSERVED: clean EOF in a synthetic short response is saved without comparing the final byte count to Content-Length");

  const args = { limit: 10 };
  const page = { recordings: [{ id: "fixture" }], next_cursor: "synthetic-cursor", next: {} };
  const preview = dropEmptyNextPage("list_recordings", args, "recordings");
  nextPage = { recordings: [] };
  assert.deepEqual(await preview(page), { ...page, next_cursor: null, next: null });
  nextPage = new Error("synthetic preview failure");
  assert.equal(await preview(page), page);
  assert.deepEqual(requests[0], ["list_recordings", { ...args, cursor: "synthetic-cursor" }]);
  console.log("PASS: readable listing probes the next page, hides an empty one and retains the cursor on error");

  const pages = new Map([
    [undefined, page],
    ["synthetic-cursor", { recordings: [], next_cursor: "later" }],
    ["later", { recordings: [{ id: "later-recording" }], next_cursor: null }],
  ]);
  nextPage = ({ cursor }) => {
    assert.ok(pages.has(cursor));
    return pages.get(cursor);
  };
  const readableStart = requests.length;
  await read("list_recordings", args, undefined, preview);
  assert.deepEqual(emitted.at(-1), { ...page, next_cursor: null, next: null });
  assert.deepEqual(requests.slice(readableStart).map(([, request]) => request.cursor), [undefined, "synthetic-cursor"]);
  console.log("OBSERVED: readable listing hides the cursor even when the empty preview itself has a continuation");

  cliProcess.argv = ["--json"];
  const jsonStart = requests.length;
  const ids = [];
  let cursor;
  do {
    await read("list_recordings", { ...args, ...(cursor ? { cursor } : {}) }, undefined, preview);
    const result = emitted.at(-1);
    ids.push(...result.recordings.map(({ id }) => id));
    cursor = result.next_cursor;
  } while (cursor && requests.length - jsonStart < pages.size);
  assert.equal(cursor, null);
  assert.deepEqual(ids, ["fixture", "later-recording"]);
  assert.deepEqual(requests.slice(jsonStart).map(([, request]) => request.cursor), [undefined, "synthetic-cursor", "later"]);
  console.log("PASS: raw JSON preserves each cursor and retrieves both fixture recordings without preview requests");
} finally {
  await rm(directory, { recursive: true, force: true });
}

const pageStart = source.indexOf("var MAX_PAGE_BYTES = 64 * 1024;");
const pageEnd = source.indexOf("// ../shared/dist/safe-fetch.js", pageStart);
assert.ok(pageStart >= 0 && pageEnd > pageStart);
const blockMethod = source.match(/^  async getTranscriptPage\(.*?^  }/ms)?.[0];
assert.ok(blockMethod);

class FixtureReadError extends Error {
  constructor(code) {
    super(code);
    this.code = code;
  }
}

const FixtureClient = new Function(
  "createHash2", "normalizeFileId", "ReadApiError",
  `${source.slice(pageStart, pageEnd)}\nreturn class FixtureClient { ${blockMethod} };`,
)(createHash, (id) => id, FixtureReadError);

const archiveClient = new FixtureClient();
const markBlock = { data_type: "mark_memo", content_id: "fixture-content", version_ms: 10 };
const transcriptBlock = { data_type: "transaction" };
let markPresent = true;
let marks = [{ start_time: 125, content: "first" }, { start_time: 750, content: "second" }];
archiveClient.getFile = async () => ({ source_list: markPresent ? [transcriptBlock, markBlock] : [transcriptBlock] });
archiveClient.loadBlock = async (block) => {
  assert.equal(block, markBlock);
  return JSON.stringify(marks);
};

const firstPage = await archiveClient.getTranscriptPage("fixture", "mark_memo", { limit: 1 });
assert.deepEqual(firstPage.items, marks.slice(0, 1));
assert.ok(firstPage.next_cursor);
assert.equal(firstPage.processing_status, "unknown");
const secondPage = await archiveClient.getTranscriptPage("fixture", "mark_memo", { cursor: firstPage.next_cursor });
assert.deepEqual(secondPage.items, marks.slice(1));
assert.equal(secondPage.next_cursor, null);
assert.ok(secondPage.complete);
console.log("PASS: selects the highlights block and preserves synthetic offsets across two pages");

markBlock.version_ms = 11;
await assert.rejects(archiveClient.getTranscriptPage("fixture", "mark_memo", { cursor: firstPage.next_cursor }),
  { code: "CONTENT_CHANGED" });
markBlock.version_ms = 10;
marks = [{ start_time: 130 }];
await assert.rejects(archiveClient.getTranscriptPage("fixture", "mark_memo", { cursor: firstPage.next_cursor }),
  { code: "CONTENT_CHANGED" });
console.log("PASS: changed source version or content prevents mixing old and new highlight pages");

marks = [{ content: "a".repeat(65536) }];
await assert.rejects(archiveClient.getTranscriptPage("fixture", "mark_memo", { limit: 1 }),
  { code: "CONTENT_TOO_LARGE" });
marks = [];
const empty = await archiveClient.getTranscriptPage("fixture", "mark_memo");
assert.equal(empty.availability, "empty");
assert.deepEqual(empty.items, []);
assert.ok(empty.complete);
markPresent = false;
await assert.rejects(archiveClient.getTranscriptPage("fixture", "mark_memo"), { code: "NOT_FOUND" });
console.log("PASS: oversized item, available empty highlights and missing highlights are distinguishable");
