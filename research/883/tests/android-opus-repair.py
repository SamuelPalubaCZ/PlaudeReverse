"""Run PLAUD's actual Android OpusTags repair using generated audio fixtures."""
from pathlib import Path
import struct
import subprocess
import sys
import tempfile

root = Path(sys.argv[1]).resolve()
sdk = root / "Plaud-AI/plaud-sdk-public/android/app/src/main/java"
relative_path = "com/plaud/template/common/OpusRepair.kt"
jars = ":".join(str(path) for path in sorted((root / "jars").glob("*.jar")))

def pages(data):
    start = 0
    while start < len(data):
        assert data[start:start + 4] == b"OggS"
        body = start + 27 + data[start + 26]
        end = body + sum(data[start + 27:body])
        yield start, body, end
        start = end
    assert start == len(data)

def with_crc(page):
    page[22:26] = bytes(4)
    checksum = 0
    for byte in page:
        checksum ^= byte << 24
        for _ in range(8):
            checksum = ((checksum << 1) ^ (0x04C11DB7 if checksum & 0x80000000 else 0)) & 0xFFFFFFFF
    struct.pack_into("<I", page, 22, checksum)
    return page

def pcm(path):
    return subprocess.check_output(
        ["ffmpeg", "-v", "error", "-xerror", "-i", str(path), "-f", "s16le", "-"],
        stderr=subprocess.PIPE,
    )

print("PLAUD Android OpusRepair.kt · pinned revision bdd0f1fe74547b8bb5ea1ff88e8ea3faab06a405", flush=True)
print("Actual repair function, generated Ogg Opus and JVM logger stub.", flush=True)
transom = root / (
    "adamrb/transom-android/app/src/main/java/io/github/adamrb/transom/common/OpusRepair.kt"
)
assert (sdk / relative_path).read_bytes().split(b"\n", 1)[1] == (
    transom.read_bytes().split(b"\n", 1)[1]
)
print("Pinned Transom repair body matches the SDK sample byte-for-byte, excluding package.", flush=True)

with tempfile.TemporaryDirectory() as folder:
    tmp = Path(folder)
    (tmp / "AppLog.kt").write_text("""
package com.plaud.template.common
object AppLog {
    fun w(tag: String, message: String, error: Throwable? = null) {
        System.err.println("$tag: ${error?.javaClass?.simpleName ?: "checked"}")
    }
}
""")
    (tmp / "Main.kt").write_text("""
import com.plaud.template.common.OpusRepair
fun main(args: Array<String>) {
    args.forEach { println(OpusRepair.repairIfNeeded(it)) }
}
""")
    subprocess.run(
        ["java", "-cp", jars, "org.jetbrains.kotlin.cli.jvm.K2JVMCompiler",
         "-no-stdlib", "-no-reflect", "-cp", jars, str(sdk / relative_path),
         str(tmp / "AppLog.kt"), str(tmp / "Main.kt"), "-d", str(tmp / "classes")],
        check=True,
        capture_output=True,
        text=True,
    )

    original = tmp / "original.opus"
    subprocess.run(
        ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "sine=frequency=440:duration=3",
         "-c:a", "libopus", "-metadata", "title=reference", str(original)],
        check=True,
    )
    good = original.read_bytes()
    layout = list(pages(good))
    start, body, end = layout[1]
    assert good[body:body + 8] == b"OpusTags"
    count_offset = body + 12 + struct.unpack_from("<I", good, body + 8)[0]
    assert struct.unpack_from("<I", good, count_offset)[0] > 0
    broken = bytearray(good)
    struct.pack_into("<I", broken, count_offset, 403)
    broken[start:end] = with_crc(broken[start:end])
    malformed = tmp / "bad-count.opus"
    malformed.write_bytes(broken)
    truncated = tmp / "missing-end.opus"
    truncated.write_bytes(good[:layout[-2][0]])

    def repair(*paths):
        result = subprocess.run(
            ["java", "-cp", f"{tmp / 'classes'}:{jars}", "MainKt", *map(str, paths)],
            capture_output=True, check=True, text=True,
        )
        return result.stdout.splitlines()

    assert repair(original, malformed, truncated) == ["false", "true", "false"]
    repaired = malformed.read_bytes()
    expected = bytearray(broken)
    struct.pack_into("<I", expected, count_offset, 0)
    expected[start:end] = with_crc(expected[start:end])
    assert repaired == expected
    assert repaired[end:] == good[end:]
    assert original.read_bytes() == good
    assert repair(malformed) == ["false"] and malformed.read_bytes() == repaired
    source_pcm = pcm(original)
    assert source_pcm == pcm(malformed)
    decoded_truncated = pcm(truncated)
    assert 0 < len(decoded_truncated) < len(source_pcm)
    print("valid source -> unchanged")
    print("impossible comment count -> zero; only count and second-page CRC modified")
    print(f"audio pages unchanged; decoded PCM matches ({len(source_pcm)} bytes)")
    print("second repair -> unchanged")
    print(f"missing last two audio pages -> repair false; FFmpeg decodes only {len(decoded_truncated)} of {len(source_pcm)} PCM bytes")
