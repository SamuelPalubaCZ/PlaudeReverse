#!/usr/bin/env python3
"""Exercise Velum's unmodified transfer choices using fake transports on the JVM."""
import hashlib
from pathlib import Path
import re
import subprocess
import sys
import tempfile

root, jars = (Path(arg).resolve() for arg in sys.argv[1:])
coroutines = jars / "kotlinx-coroutines-core-jvm-1.8.1.jar"
assert hashlib.sha256(coroutines.read_bytes()).hexdigest() == (
    "f3d4f5de1c391bbcc20f3b3435ccbac013521e76b6902d7d59635ec15c1f797e"
)
kotlin = "src/commonMain/kotlin/dev/velum"
protocol = root / "plaud-protocol" / kotlin / "protocol"
coordinator = root / "ble" / kotlin / "ble/wifi/WifiTransferCoordinator.kt"
view_model = root / "composeApp" / kotlin / "app/ui/DeviceViewModel.kt"
source = coordinator.read_text()
boundary = "    /** Collect first sealed frame"
assert source.count(boundary) == 1
transfer_only = source.split(boundary)[0] + "}\n"
gate = re.search(
    r"^        val canTryWifi = .*?(?=^        if \(canTryWifi\))",
    view_model.read_text(),
    re.M | re.S,
)[0]

models = """
package dev.velum.protocol

data class HandshakeResponse(
    val wifiSupported: Boolean,
    val audioChannels: Int,
    val oggAudio: Boolean,
)
class CommandTable {
    companion object {
        @Suppress("UNUSED_PARAMETER")
        fun forModel(model: DeviceModel, protocol: Int) = CommandTable()
    }
}
"""

transport = """
package dev.velum.ble.wifi

import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.MutableSharedFlow

object WifiTransferServer { const val DEFAULT_PORT = 0 }
object WifiTransferPreamble { fun defaultToken() = ByteArray(0) }

class WifiFastTransferSession(
    private val events: MutableList<String>,
    private val failure: String? = null,
) {
    private val failures = MutableSharedFlow<String>()
    fun pathFailures(): Flow<String> = failures

    @Suppress("UNUSED_PARAMETER")
    suspend fun start(ssid: String, password: String, port: Int,
                      ssidIsPattern: Boolean, preamble: ByteArray, bindHost: String?) {
        events.add("wifi-start")
        failure?.let { failures.emit(it) }
    }

    suspend fun stop() { events.add("wifi-stop") }
}
"""

checks = """
import dev.velum.ble.wifi.WifiFastTransferSession
import dev.velum.ble.wifi.WifiTransferCoordinator
import dev.velum.protocol.DeviceCapabilities
import dev.velum.protocol.DeviceCapabilityRegistry
import dev.velum.protocol.HandshakeResponse
import kotlinx.coroutines.awaitCancellation
import kotlinx.coroutines.runBlocking
import kotlin.time.Duration.Companion.milliseconds

class Factory(val isSupported: Boolean)
class Partial(private val bytes: Long) { fun length() = bytes }

fun acceptsWifi(
    caps: DeviceCapabilities?, sizeBytes: Long, partial: Partial? = null,
    initialClient: Any? = Unit, preferWifiFastPath: () -> Boolean = { true },
    wifiTransferFactory: Factory = Factory(true),
): Boolean {
""" + gate + """
    return canTryWifi
}

fun main() = runBlocking {
    val profile = DeviceCapabilityRegistry.detect(883)
    val noWifi = DeviceCapabilityRegistry.detect(883, handshake = HandshakeResponse(false, 1, true))
    check(22 in profile.defaultProtocolMin..profile.defaultProtocolMax)
    check(acceptsWifi(profile, 42))
    check(!acceptsWifi(noWifi, 42))
    check(!acceptsWifi(profile, 42, Partial(10)))
    check(!acceptsWifi(profile, 0))
    check(!acceptsWifi(profile, 42, initialClient = null))
    check(!acceptsWifi(profile, 42, preferWifiFastPath = { false }))
    check(!acceptsWifi(profile, 42, wifiTransferFactory = Factory(false)))
    println("PASS: profile 883 allows a fresh known-size download; disabled Wi-Fi, unknown size and saved partials use BLE")

    val events = mutableListOf<String>()
    val bytes = byteArrayOf(1, 2, 3)
    fun controller(failure: String? = null, caps: DeviceCapabilities = profile) =
        WifiTransferCoordinator(
            sessionFactory = { events.add("factory"); WifiFastTransferSession(events, failure) },
            bleDownload = { events.add("ble"); bytes },
            wifiTimeout = 500.milliseconds,
            capabilities = caps,
        )
    val successful = controller().transferOrFallback("sample", "") { bytes }
    check(successful == WifiTransferCoordinator.Outcome.Wifi(bytes))
    check(events == listOf("factory", "wifi-start", "wifi-stop"))
    println("PASS: complete Wi-Fi result does not call BLE")

    events.clear()
    val unsupported = controller(caps = noWifi).transferOrFallback("sample", "") { error("unused") }
    check(unsupported is WifiTransferCoordinator.Outcome.BleFallback)
    check(events == listOf("ble"))

    events.clear()
    val peerClosed = controller("wifi_peer_closed").transferOrFallback("sample", "") { awaitCancellation() }
    check(peerClosed == WifiTransferCoordinator.Outcome.BleFallback(bytes, "wifi_peer_closed"))
    check(events == listOf("factory", "wifi-start", "ble", "wifi-stop"))
    println("PASS: a reported path failure starts BLE and closes the Wi-Fi session afterward")

    events.clear()
    val timedOut = controller().transferOrFallback("sample", "") { awaitCancellation() }
    check(timedOut == WifiTransferCoordinator.Outcome.BleFallback(bytes, "wifi_timeout"))
    check(events == listOf("factory", "wifi-start", "ble", "wifi-stop"))
    println("PASS: timeout takes the same fallback path")

    events.clear()
    val factoryFailure = WifiTransferCoordinator(
        sessionFactory = { error("factory failure") },
        bleDownload = { events.add("ble"); bytes },
    )
    val escaped = runCatching { factoryFailure.transferOrFallback("sample", "") { bytes } }.exceptionOrNull()
    check(escaped?.message == "factory failure")
    check(events.isEmpty())
    println("OBSERVED: an exception constructing the Wi-Fi session escapes without BLE fallback")
    println("No real Wi-Fi, BLE, connection authorization or recorder used.")
}
"""

with tempfile.TemporaryDirectory() as work:
    temporary = Path(work)
    inputs = []
    for name, body in (
        ("Coordinator.kt", transfer_only),
        ("Models.kt", models),
        ("DeviceModel.kt", "package dev.velum.protocol\n" + re.search(
            r"^enum class DeviceModel.*?^}", (protocol / "DeviceModel.kt").read_text(),
            re.M | re.S,
        )[0]),
        ("Transport.kt", transport),
        ("Check.kt", checks),
    ):
        file = temporary / name
        file.write_text(body, encoding="utf-8")
        inputs.append(str(file))
    classes = temporary / "classes"
    classpath = ":".join(str(path) for path in sorted(jars.glob("*.jar")))
    subprocess.run(
        [
            "java", "-cp", str(jars / "*"),
            "org.jetbrains.kotlin.cli.jvm.K2JVMCompiler", "-no-stdlib", "-no-reflect",
            "-cp", classpath, *inputs,
            str(protocol / "DeviceCapabilities.kt"), "-d", str(classes),
        ],
        check=True,
    )
    subprocess.run(["java", "-cp", f"{classes}:{jars / '*'}", "CheckKt"], check=True, timeout=15)
