/** Check an imported synthetic clip in OpenPlod's built web interface after restart. */
import assert from "node:assert/strict";
import { createHash } from "node:crypto";
import { readFile } from "node:fs/promises";
import { join } from "node:path";
import { pathToFileURL } from "node:url";

const [repo, executablePath, base, recordingId, expectedHash, engine = "chromium", sourceName] = process.argv.slice(2);
assert.equal(new URL(base).hostname, "127.0.0.1");
assert.ok(["chromium", "webkit"].includes(engine));
const engines = await import(pathToFileURL(join(repo, "node_modules/playwright-core/index.mjs")));
const browser = await engines[engine].launch({ executablePath: executablePath || undefined, headless: true });
try {
  const page = await browser.newPage({ acceptDownloads: true, serviceWorkers: "block" });
  page.setDefaultTimeout(5000);
  const externalRequests = [];
  const pageErrors = [];
  const audioRequests = [];
  page.on("pageerror", error => pageErrors.push(error.message));
  await page.route("**/*", async route => {
    const req = route.request();
    const address = new URL(req.url());
    if (address.origin !== base) {
      externalRequests.push(address.origin);
      return route.abort();
    }
    if (address.pathname === `/api/recordings/${recordingId}/audio`) {
      audioRequests.push(req.headers().range ?? null);
    }
    const skipSetup = req.method() === "POST" && address.pathname === "/api/onboarding/complete"
      && req.postDataJSON()?.skipped === true;
    assert.ok(["GET", "HEAD"].includes(req.method()) || skipSetup);
    return route.continue({
      headers: { ...req.headers(), "X-OpenPlod-Token": process.env.OPENPLOD_TEST_TOKEN },
    });
  });
  const reply = await page.goto(`${base}/recording/${recordingId}`);
  assert.equal(reply.status(), 200);
  const setup = page.getByRole("button", { name: "Skip setup", exact: true });
  const player = page.getByRole("region", { name: "Audio player" });
  const play = player.getByRole("button", { name: "Play", exact: true });
  const firstView = await Promise.race([
    setup.waitFor({ state: "visible" }).then(() => "setup"),
    play.waitFor({ state: "visible" }).then(() => "player"),
  ]);
  if (firstView === "setup") {
    await setup.click();
    await setup.waitFor({ state: "hidden" });
  }
  const element = player.locator("audio");
  await element.evaluate(audio => { audio.muted = true; });
  let initialDuration;
  if (sourceName) {
    await page.waitForFunction(() => Number.isFinite(document.querySelector(".player-strip audio")?.duration));
    initialDuration = await element.evaluate(audio => audio.duration);
  }
  await play.click();
  await page.waitForFunction(() => {
    const audio = document.querySelector(".player-strip audio");
    return audio && audio.currentTime > 0.1 && !audio.paused;
  });
  await player.getByRole("button", { name: "Pause", exact: true }).click();
  assert.equal(await element.evaluate(audio => audio.paused), true);
  const duration = await element.evaluate(audio => audio.duration);
  if (sourceName) {
    assert.ok(Math.abs(duration - 2) < 0.1, duration);
    console.log(`OBSERVED: ${engine} ${browser.version()} ${sourceName}, duration initially ${initialDuration.toFixed(3)} s, after play and pause ${duration.toFixed(3)} s`);
  } else {
    assert.equal(duration, 2);
  }
  assert.match(await element.evaluate(audio => audio.currentSrc), /^blob:/);
  assert.deepEqual(audioRequests, [null]);
  console.log("PASS: actual OpenPlod web player advances audio and pauses after a clean restart");

  await page.context().setOffline(true);
  const slider = player.getByRole("slider", { name: "Seek in audio" });
  if (sourceName) {
    await slider.evaluate(input => {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(input, "1.5");
      input.dispatchEvent(new Event("input", { bubbles: true }));
      input.dispatchEvent(new Event("change", { bubbles: true }));
    });
  } else {
    await slider.press("End");
    await slider.press("ArrowLeft");
  }
  const target = sourceName ? 1.5 : 1.9;
  await page.waitForFunction(() => {
    const audio = document.querySelector(".player-strip audio");
    return audio?.paused;
  });
  await page.waitForFunction(time => {
    const audio = document.querySelector(".player-strip audio");
    return audio && Math.abs(audio.currentTime - time) < 0.02;
  }, target);
  await play.click();
  await page.waitForFunction(() => document.querySelector(".player-strip audio")?.ended);
  if (sourceName) {
    const final = await element.evaluate(audio => ({ duration: audio.duration, position: audio.currentTime }));
    console.log(`OBSERVED: ${sourceName}, ended event at ${final.position.toFixed(3)} s, reported duration ${final.duration.toFixed(3)} s`);
  }
  assert.deepEqual(audioRequests, [null]);
  console.log("PASS: with the browser offline, seek succeeds and the player emits ended without another request");

  await page.getByRole("button", { name: "Export", exact: true }).click();
  const downloadPromise = page.waitForEvent("download");
  await page.getByRole("menuitem", { name: "Original audio", exact: true }).click();
  const download = await downloadPromise;
  if (sourceName) {
    assert.equal(download.suggestedFilename(), sourceName);
  }
  const bytes = await readFile(await download.path());
  assert.equal(createHash("sha256").update(bytes).digest("hex"), expectedHash);
  assert.deepEqual(externalRequests, []);
  assert.deepEqual(pageErrors, []);
  console.log("PASS: original audio downloaded from the UI with matching bytes; web page used no external origin");
} finally {
  await browser.close();
}
