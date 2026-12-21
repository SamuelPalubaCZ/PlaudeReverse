/** Test the upstream local storage provider using a synthetic WAV and no server. */
import assert from "node:assert/strict";
import { execFileSync } from "node:child_process";
import { mkdtemp, readFile, rm, writeFile } from "node:fs/promises";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { pathToFileURL } from "node:url";

const source = process.argv[2];
const work = await mkdtemp(join(tmpdir(), "riffado-local-"));
try {
    const storageSource = await readFile(join(source, "src/lib/storage/local-storage.ts"), "utf8");
    const envImport = 'import { env } from "../env";';
    assert.ok(storageSource.includes(envImport));
    const entry = join(work, "local-storage.ts");
    await writeFile(entry, storageSource.replace(envImport, 'const env = { LOCAL_STORAGE_PATH: "" };'));
    await writeFile(join(work, "errors.ts"), await readFile(join(source, "src/lib/storage/errors.ts")));
    const { LocalStorage } = await import(pathToFileURL(entry).href);
    const disk = join(work, "storage");
    const fixture = join(work, "source.wav");
    execFileSync("ffmpeg", ["-v", "error", "-f", "lavfi", "-i", "sine=sample_rate=16000:duration=1", fixture]);
    const original = await readFile(fixture);
    const key = "test-user/uploaded-test.wav";
    await new LocalStorage(disk).uploadFile(key, original, "audio/wav");

    const reopened = new LocalStorage(disk);
    assert.equal(await reopened.getObjectSize(key), original.length);
    assert.deepEqual(await reopened.downloadFile(key), original);
    console.log("PASS: the actual Riffado local provider preserves WAV bytes after reopening");

    const range = await reopened.downloadStream(key, { start: 17, end: 63 });
    const streamed = [];
    for await (const chunk of range) streamed.push(chunk);
    assert.deepEqual(Buffer.concat(streamed), original.subarray(17, 64));
    console.log("PASS: the local provider reads the exact inclusive byte range for playback");

    await assert.rejects(reopened.downloadStream("test-user/absent.wav"), { code: "ENOENT" });
    const moved = new LocalStorage(join(work, "missing-root"));
    await assert.rejects(moved.downloadStream(key), { name: "StorageRootMissingError" });
    console.log("PASS: a missing recording is distinguishable from an unavailable storage root");
} finally {
    await rm(work, { recursive: true, force: true });
}
