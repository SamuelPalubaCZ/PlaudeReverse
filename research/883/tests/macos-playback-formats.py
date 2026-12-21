"""Compare direct local playback on macOS; pass the Playwright core index.mjs path."""
from pathlib import Path
import subprocess
import sys
import tempfile


swift = r"""
import Foundation
import AVFoundation

let files = CommandLine.arguments.dropFirst().map { URL(fileURLWithPath: $0) }
for url in files {
    do {
        let player = try AVAudioPlayer(contentsOf: url)
        let prepared = player.prepareToPlay()
        player.currentTime = 1.5
        let result = String(format: "ready=%@ duration=%.3f seek=%.3f",
                            prepared.description, player.duration, player.currentTime)
        print("AVAudioPlayer \(url.pathExtension): \(result)")
    } catch {
        let ns = error as NSError
        print("AVAudioPlayer \(url.pathExtension): rejected \(ns.domain) \(ns.code)")
    }
}

"""

browser = r'''
import { readFile } from "node:fs/promises";
import { pathToFileURL } from "node:url";
const [core, ...paths] = process.argv.slice(2);
const { webkit } = await import(pathToFileURL(core));
const browser = await webkit.launch();
try {
    const page = await browser.newPage();
    await page.route(/https?:/, route => route.abort());
    await page.setContent('<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; media-src blob:">');
    for (const [mime, path] of ["audio/wav", "audio/mpeg", "audio/ogg", "audio/webm"].map((mime, i) => [mime, paths[i]])) {
        const data = (await readFile(path)).toString("base64");
        const result = await page.evaluate(async ({mime, data}) => {
            const audio = new Audio();
            document.body.append(audio);
            audio.muted = true;
            const source = URL.createObjectURL(new Blob([Uint8Array.from(atob(data), c => c.charCodeAt(0))], {type: mime}));
            const event = (name) => new Promise((resolve, reject) => {
                const timer = setTimeout(() => reject(new Error("timeout at " + name)), 4000);
                audio.addEventListener(name, () => { clearTimeout(timer); resolve(); }, { once: true });
                audio.addEventListener("error", () => { clearTimeout(timer); reject(new Error("media code " + audio.error.code)); }, { once: true });
            });
            try {
                const loaded = event("loadedmetadata");
                audio.src = source;
                audio.load();
                await loaded;
                const seeking = event("seeked");
                audio.currentTime = 1.5;
                await seeking;
                const seek = audio.currentTime;
                const ended = event("ended");
                await audio.play();
                await ended;
                return "duration=" + audio.duration.toFixed(3) + " seek=" + seek.toFixed(3) + " ended=" + audio.ended;
            } catch (error) {
                return "rejected " + error.message;
            } finally {
                audio.remove();
                URL.revokeObjectURL(source);
            }
        }, { mime, data });
        console.log("WebKit " + path.split(".").at(-1) + ": " + result);
    }
} finally {
    await browser.close();
}
'''


with tempfile.TemporaryDirectory() as work:
    directory = Path(work)
    wav = directory / "signal.wav"
    ffmpeg = ["ffmpeg", "-nostdin", "-v", "error"]
    def run(*command):
        subprocess.run([*ffmpeg, *command], check=True)

    run("-f", "lavfi", "-i", "sine=frequency=445:sample_rate=48000:duration=2", str(wav))
    mp3, ogg, webm = (directory / f"signal.{suffix}" for suffix in ("mp3", "ogg", "webm"))
    run("-i", str(wav), "-c:a", "libmp3lame", str(mp3))
    run("-i", str(wav), "-c:a", "libopus", str(ogg))
    run("-i", str(ogg), "-c:a", "copy", str(webm))
    for path in (wav, mp3, ogg, webm):
        pcm = subprocess.check_output([*ffmpeg, "-i", str(path), "-f", "s16le", "-"])
        print(f"FFmpeg {path.suffix[1:]}: decoded {len(pcm) // 2} mono samples at 48000 Hz")
    source = directory / "Playback.swift"
    source.write_text(swift)
    binary = directory / "playback"
    subprocess.run(["swiftc", str(source), "-o", str(binary)], check=True)
    inputs = list(map(str, (wav, mp3, ogg, webm)))
    native = subprocess.check_output([str(binary), *inputs], text=True, timeout=8)
    print(native, end="")
    assert "AVAudioPlayer wav: ready=true" in native
    script = directory / "webkit.mjs"
    script.write_text(browser)
    web = subprocess.check_output(["node", str(script), sys.argv[1], *inputs], text=True, timeout=28)
    print(web, end="")
    for extension in ("wav", "mp3", "ogg", "webm"):
        row = next(line for line in web.splitlines() if line.startswith(f"WebKit {extension}:"))
        assert row.endswith("ended=true"), row
        assert "seek=1.500" in row, row
