"""Run offscribe's listing assembler against synthetic application-data pages."""
from pathlib import Path
import re
import subprocess
import sys
import tempfile

root = Path(sys.argv[1]).resolve()
core = root / "maxx1337/offscribe/shared/src/commonMain/kotlin/de/offscribe/core"
jars = ":".join(str(path) for path in sorted((root / "jars").glob("*.jar")))
responses = (core / "plaud/PlaudResponses.kt").read_text()
packets = (core / "plaud/PlaudPackets.kt").read_text()

record_start = responses.index("data class DeviceRecording(")
record_end = responses.index("\n}\n", responses.index("class SessionListAssembler(")) + 2
response_predicate = re.search(r"^fun ByteArray\.isResponse.*\n[^\n]*", responses, re.M)[0]
exception = re.search(r"^open class PlaudProtocolException.*", responses, re.M)[0]
response_constant = re.search(r"const val TYPE_RESPONSE = [^\n]*", packets)[0]
list_constant = re.search(r"const val SESSION_LIST = [^\n]*", packets)[0]
assembler = """
package de.offscribe.core.plaud

import de.offscribe.core.bytes.u16le
import de.offscribe.core.bytes.u32le
import de.offscribe.core.bytes.u8

object PlaudPackets {
""" + response_constant + """
}

object PlaudCommand {
""" + list_constant + """
}
""" + exception + "\n" + response_predicate + "\n" + responses[record_start:record_end]

cases = """
import de.offscribe.core.plaud.PlaudCommand
import de.offscribe.core.plaud.PlaudPackets
import de.offscribe.core.plaud.PlaudProtocolException
import de.offscribe.core.plaud.SessionListAssembler
import java.nio.ByteBuffer
import java.nio.ByteOrder

private const val requestId = 12L

private fun page(count: Int, offset: Int, vararg ids: Int, request: Long = requestId): ByteArray =
    ByteBuffer.allocate(11 + ids.size * 10).order(ByteOrder.LITTLE_ENDIAN).apply {
        put(PlaudPackets.TYPE_RESPONSE.toByte())
        putShort(PlaudCommand.SESSION_LIST.toShort())
        putInt(request.toInt())
        putShort(count.toShort())
        putShort(offset.toShort())
        for (id in ids) {
            putInt(id)
            putInt(480)
            put(1)
            put(2)
        }
    }.array()

private fun rejected(label: String, message: String, block: () -> Unit) {
    val result = runCatching(block).exceptionOrNull()
    check(result is PlaudProtocolException && result.message == message)
    println("$label -> rejected: $message")
}

fun main() {
    check(SessionListAssembler(requestId, 22).add(page(0, 0)) == emptyList<Any>())
    println("explicit empty response -> 0 entries")
    val ordered = SessionListAssembler(requestId, 22)
    check(ordered.add(page(2, 1, 202)) == null)
    check(ordered.add(page(2, 1, 202)) == null)
    val complete = ordered.add(page(2, 0, 101))!!
    check(complete.map { it.sessionId } == listOf(101L, 202L))
    check(complete.all { it.sizeBytes == 480L && it.scene == 2 && it.attribute == 1 })
    println("out of order with identical duplicate -> incomplete until all slots, then 101, 202")
    val concurrent = SessionListAssembler(requestId, 22)
    check(concurrent.add(page(3, 0, 101)) == null)
    rejected("count changed", "Recording count changed during listing") {
        concurrent.add(page(2, 1, 202))
    }
    rejected("conflicting duplicate", "Conflicting recording-list pages") {
        concurrent.add(page(3, 0, 202))
    }
    rejected("same session in two slots", "Duplicate recording IDs") {
        SessionListAssembler(requestId, 22).add(page(2, 0, 101, 101))
    }
    rejected("old request", "Recording-list response for another request") {
        SessionListAssembler(requestId, 22).add(page(2, 0, 101, request = requestId - 1))
    }
    rejected("partial entry", "Truncated recording-list page") {
        val full = page(1, 0, 101)
        SessionListAssembler(requestId, 22).add(full.copyOf(full.size - 1))
    }
    rejected("past last slot", "Recording-list page out of range") {
        SessionListAssembler(requestId, 22).add(page(1, 1, 101))
    }
}
"""

print("offscribe 5bb1010e7981bb061500beac0dbacb26d5db60dc · SessionListAssembler", flush=True)
print("Synthetic metadata only; no connection and no protected sample files.", flush=True)
with tempfile.TemporaryDirectory() as folder:
    tmp = Path(folder)
    (tmp / "Assembler.kt").write_text(assembler)
    (tmp / "Main.kt").write_text(cases)
    compiler = "org.jetbrains.kotlin.cli.jvm.K2JVMCompiler"
    subprocess.run(
        ["java", "-cp", jars, compiler, "-no-stdlib", "-no-reflect", "-cp", jars,
         str(core / "bytes/Bytes.kt"), str(tmp / "Assembler.kt"), str(tmp / "Main.kt"),
         "-d", str(tmp / "classes")],
        check=True,
    )
    subprocess.run(["java", "-cp", f"{tmp / 'classes'}:{jars}", "MainKt"], check=True)
