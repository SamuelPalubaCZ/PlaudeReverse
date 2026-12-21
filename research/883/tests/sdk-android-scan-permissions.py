#!/usr/bin/env python3
"""Exercise the Android template's permission callback and scan scheduling."""
from pathlib import Path
import re
import subprocess
import sys
import tempfile

sdk, jars = map(Path, sys.argv[1:])
source = (sdk / "android/app/src/main/java/com/plaud/template/ui/onboarding/ScanningActivity.kt").read_text()


def section(start, end):
    offset = source.index(start)
    return source[offset:source.index(end, offset)]


code = r"""
object Build {
    object VERSION { var SDK_INT = 31 }
    object VERSION_CODES { const val S = 31 }
}
object Manifest {
    object permission {
        const val BLUETOOTH_SCAN = "scan"
        const val BLUETOOTH_CONNECT = "connect"
        const val ACCESS_FINE_LOCATION = "location"
    }
}
object ActivityResultContracts { class RequestMultiplePermissions }
object PackageManager { const val PERMISSION_GRANTED = 0 }
object ContextCompat {
    fun checkSelfPermission(activity: Scanning, name: String) = if (name in activity.granted) 0 else -1
}
object R { object string { const val bluetooth_permission_denied = "denied" } }
class Label { var text = "" }
class Binding { val statusLabel = Label() }
interface Activity { fun onResume() {} }
class DeviceManager { var scans = 0; fun startScan() { scans++ } }
class LifecycleScope {
    val pending = mutableListOf<suspend () -> Unit>()
    fun launch(action: suspend () -> Unit) { pending += action }
}
class Scanning : Activity {
    val granted = mutableSetOf<String>()
    val deviceManager = DeviceManager()
    val binding = Binding()
    val lifecycleScope = LifecycleScope()
    var awaitingDisconnectSettle = true
    val isFinishing = false
    var requested = emptyList<String>()
    lateinit var permissionResult: (Map<String, Boolean>) -> Unit
    fun getString(id: String) = id
    fun startAnimations() {}
    fun registerForActivityResult(
        contract: ActivityResultContracts.RequestMultiplePermissions,
        callback: (Map<String, Boolean>) -> Unit,
    ): Launcher {
        permissionResult = callback
        return Launcher()
    }
    inner class Launcher {
        fun launch(permissions: Array<String>) { requested = permissions.toList() }
    }
    PERMISSION_DECLARATIONS
    RESUME
    companion object { SETTLE }
}

fun main() {
    val legacy = Scanning()
    Build.VERSION.SDK_INT = 30
    legacy.onResume()
    check(legacy.requested == listOf("location") && legacy.deviceManager.scans == 0)
    val current = Scanning()
    Build.VERSION.SDK_INT = 31
    current.onResume()
    check(current.requested == listOf("scan", "connect") && current.deviceManager.scans == 0)
    current.permissionResult(mapOf("scan" to true, "connect" to false))
    check(current.binding.statusLabel.text == "denied" && current.deviceManager.scans == 0)
    println("PASS: requests location on API 30 and both Bluetooth permissions on API 31; explicit denial blocks scan")

    val alreadyGranted = Scanning()
    alreadyGranted.granted += listOf("scan", "connect")
    alreadyGranted.onResume()
    check(alreadyGranted.deviceManager.scans == 0 && alreadyGranted.lifecycleScope.pending.size == 1)
    check(!alreadyGranted.awaitingDisconnectSettle)
    current.permissionResult(mapOf("scan" to true, "connect" to true))
    check(current.deviceManager.scans == 1 && current.lifecycleScope.pending.isEmpty())
    check(current.awaitingDisconnectSettle)
    println("PASS: already-granted path schedules settling; newly granted callback starts immediately")

    val cancelled = Scanning()
    cancelled.onResume()
    cancelled.permissionResult(emptyMap())
    check(cancelled.deviceManager.scans == 1 && cancelled.binding.statusLabel.text.isEmpty())
    println("OBSERVED: an empty permission result starts a scan without confirming either permission")
}
"""
permission = section("    private val blePermissions:", "    override fun onCreate(")
resume = section("    override fun onResume()", "    override fun onPause()")
settle = re.search(r"private const val DISCONNECT_SETTLE_MS = [0-9_]+L", source)
assert settle is not None
code = code.replace("SETTLE", settle[0]).replace("PERMISSION_DECLARATIONS", permission).replace("RESUME", resume)

with tempfile.TemporaryDirectory(prefix="plaud-android-scan-permissions-") as work:
    directory = Path(work)
    program = directory / "Main.kt"
    program.write_text(code)
    dependencies = ":".join(str(jars / name) for name in (
        "kotlin-stdlib-1.9.24.jar", "kotlinx-coroutines-core-jvm-1.8.1.jar",
    ))
    output = directory / "test.jar"
    subprocess.run(["java", "-cp", f"{jars}/*", "org.jetbrains.kotlin.cli.jvm.K2JVMCompiler",
                    "-nowarn", "-no-stdlib", "-no-reflect", "-classpath", dependencies,
                    "-d", str(output), str(program)], check=True)
    subprocess.run(["java", "-cp", f"{dependencies}:{output}", "MainKt"], check=True)
