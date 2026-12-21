/** Check an authorized, already-local format using synthetic metadata pages only. */
import assert from "node:assert/strict";
import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { Database } from "bun:sqlite";

const root = resolve(process.argv[2]);
const { extractPlaudOggMarkersFromBuffer, syncPlaudHardwareMarkers } =
    await import(join(root, "src/sync/plaud-ogg-markers.ts"));
const { RecordingBookmarks } = await import(join(root, "src/library/bookmarks.ts"));

// Same small-page fixture geometry as upstream. These pages are not playable audio.
function page(sequence, ...packets) {
    const header = Buffer.alloc(27 + packets.length);
    header.write("OggS");
    header[5] = sequence === 0 ? 2 : 0;
    header.writeUInt32LE(42, 14);
    header.writeUInt32LE(sequence, 18);
    header[26] = packets.length;
    packets.forEach((packet, index) => {
        assert(packet.length < 255);
        header[27 + index] = packet.length;
    });
    return Buffer.concat([header, ...packets]);
}

function marker(milliseconds) {
    const packet = Buffer.alloc(23);
    packet.write("PTAG");
    packet[4] = 1;
    packet[5] = 1;
    packet.writeUInt32LE(milliseconds, 6);
    return packet;
}

const header = page(0, Buffer.from("PLAUD.AI"));
const separate = Buffer.concat([header, page(1, marker(10_000)), page(2, marker(20_000))]);
assert.deepEqual(extractPlaudOggMarkersFromBuffer(separate), [10, 20]);
console.log("PASS: PTAG packets on separate pages produce two bookmarks");

const packed = Buffer.concat([header, page(1, marker(10_000), marker(20_000))]);
assert.deepEqual(extractPlaudOggMarkersFromBuffer(packed), [10]);
console.log("OBSERVED: two complete packets on one page produce only the first bookmark");

const close = Buffer.concat([header, page(1, marker(10_000)), page(2, marker(11_500))]);
assert.deepEqual(extractPlaudOggMarkersFromBuffer(close), [10]);
console.log("OBSERVED: two separate marks 1.5 seconds apart collapse into one");

const directory = mkdtempSync(join(tmpdir(), "openplod-ptag-audit-"));
const database = new Database(":memory:");
try {
    const path = join(directory, "recording.ogg");
    const id = "11111111-1111-4111-8111-111111111111";
    database.exec(`
        CREATE TABLE recordings (
            id TEXT PRIMARY KEY, file_path TEXT, duration_seconds INTEGER,
            retention_state TEXT NOT NULL DEFAULT 'active'
        );
        CREATE TABLE transcripts (
            id TEXT PRIMARY KEY, recording_id TEXT, segments TEXT, created_at TEXT
        );
    `);
    database.query("INSERT INTO recordings(id, file_path, duration_seconds) VALUES(?, ?, ?)").run(id, path, 30);
    const bookmarks = new RecordingBookmarks(database);
    syncPlaudHardwareMarkers(database, bookmarks, id);
    assert.deepEqual(bookmarks.list(id), []);
    writeFileSync(path, separate);
    syncPlaudHardwareMarkers(database, bookmarks, id);
    assert.deepEqual(bookmarks.list(id), []);
    console.log("OBSERVED: an initial scan without Ogg prevents re-scan after the Ogg arrives");
} finally {
    database.close();
    rmSync(directory, { recursive: true, force: true });
}
console.log("Synthetic local metadata only; no recorder, authorization or audio transfer used.");
