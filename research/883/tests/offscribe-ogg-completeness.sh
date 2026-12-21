#!/usr/bin/env bash
# Compare Offscribe's shared Ogg reader and validator using only generated audio.
set -euo pipefail

checkout=${1:?Usage: offscribe-ogg-completeness.sh OFFSCRIBE_CHECKOUT JAR_DIR}
jars=${2:?A directory with the Kotlin compiler and runtime jars is required}
main="$checkout/shared/src/commonMain/kotlin/de/offscribe/core"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

ffmpeg -v error -f lavfi -i 'sine=frequency=523:sample_rate=48000:duration=4' \
  -c:a libopus -frame_duration 20 "$work/complete.ogg"

python3 - "$work" <<'PY'
from pathlib import Path
import sys

work = Path(sys.argv[1])
whole = (work / "complete.ogg").read_bytes()
pages = []
offset = 0
while offset < len(whole):
    if whole[offset:offset + 4] != b"OggS":
        raise ValueError("Unexpected Ogg page header")
    table = offset + 27
    payload = table + whole[offset + 26]
    end = payload + sum(whole[table:payload])
    pages.append(whole[offset:end])
    offset = end
assert len(pages) >= 6 and pages[-1][5] & 4

(work / "absent-end.ogg").write_bytes(b"".join(pages[:-1]))
(work / "half-end.ogg").write_bytes(b"".join(pages[:-1]) + pages[-1][:len(pages[-1]) // 2])
(work / "missing-middle.ogg").write_bytes(b"".join(pages[:3] + pages[4:]))
(work / "duplicate.ogg").write_bytes(b"".join(pages[:4] + pages[3:]))
damaged = bytearray(pages[3])
damaged[-1] ^= 1
(work / "bad-crc.ogg").write_bytes(b"".join(pages[:3] + [damaged] + pages[4:]))
PY

cat > "$work/Check.kt" <<'KOTLIN'
import de.offscribe.core.audio.OggOpusDemuxer
import de.offscribe.core.audio.OggValidator
import de.offscribe.core.audio.OpusPacket
import java.io.File

private fun errorLabel(error: Throwable): String =
    error.message.orEmpty().lineSequence().first().substringBefore(";")

fun main(args: Array<String>) {
    var completeSamples = 0
    for (name in listOf("complete", "absent-end", "half-end", "missing-middle", "duplicate", "bad-crc")) {
        val chunks = File(args[0], "$name.ogg").readBytes()
            .asSequence().chunked(257).map { it.toByteArray() }.toList()
        val validator = OggValidator(1)
        val validation = runCatching {
            chunks.forEach(validator::feed)
            validator.finish()
        }
        val demuxer = OggOpusDemuxer()
        var concealmentSamples = 0
        val reading = runCatching {
            val packets: List<OpusPacket> = chunks.flatMap(demuxer::feed)
            demuxer.finish()
            concealmentSamples = packets.filter { it.data.size == 1 }.sumOf { it.samples }
            packets.sumOf { it.samples }
        }
        val render = validation.fold(
            { "ok, missingPages=${it.missingPages}, duration=${it.durationSeconds}" },
            { "rejected, ${errorLabel(it)}" }
        )
        val packets = reading.fold(
            { "ok, packetSamples=$it, concealmentSamples=$concealmentSamples, missingPages=${demuxer.missingPages}" },
            { "rejected, ${errorLabel(it)}" }
        )
        println("$name | validator $render | reader $packets")
        when (name) {
            "complete" -> {
                check(validation.getOrThrow().durationSeconds == 4.0)
                completeSamples = reading.getOrThrow()
                check(concealmentSamples == 0)
            }
            "absent-end", "half-end" -> {
                check(validation.isFailure)
                check(reading.getOrThrow() in 1 until completeSamples)
            }
            "missing-middle" -> {
                check(validation.getOrThrow().missingPages == 1)
                check(reading.getOrThrow() == completeSamples && demuxer.missingPages == 1)
                check(concealmentSamples == 48_000)
            }
            "duplicate", "bad-crc" -> check(validation.isFailure && reading.isFailure)
        }
    }
}
KOTLIN

java -cp "$jars/*" org.jetbrains.kotlin.cli.jvm.K2JVMCompiler \
  -no-stdlib -no-reflect -classpath "$jars/kotlin-stdlib-1.9.24.jar" -d "$work/check.jar" \
  "$main/bytes/Bytes.kt" "$main/audio/OggCrc.kt" "$main/audio/OggValidator.kt" \
  "$main/audio/OggOpusDemuxer.kt" "$work/Check.kt"
java -cp "$jars/*:$work/check.jar" CheckKt "$work"
