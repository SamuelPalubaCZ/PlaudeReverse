"""Replay OTA UI state handling from the Android template with no SDK or recorder."""
from pathlib import Path
import subprocess
import sys
import tempfile

repo, jars = (Path(arg).resolve() for arg in sys.argv[1:])
src = repo / "android/app/src/main/java/com/plaud/template"
manager = (src / "managers/DeviceManager.kt").read_text()
sheet = (src / "ui/settings/FirmwareUpdateSheet.kt").read_text()

def method(text, signature):
    start = text.index(signature)
    end = text.index("\n    }", start)
    return text[start:end + len("\n    }")]

harness = r"""
package com.plaud.template.models

import java.io.File

class FirmwareUpdateInfo(val hasUpdate: Boolean)
class FirmwareDownloadResult(val success: Boolean, val file: File?, val error: String?)
class FirmwareInstallResult
class UpdateProgress(val progress: Int)
interface FirmwareUpdateCallback {
    fun onUpdateCheckResult(result: Result<FirmwareUpdateInfo>)
    fun onDownloadProgress(progress: UpdateProgress)
    fun onDownloadComplete(result: FirmwareDownloadResult)
    fun onInstallProgress(progress: UpdateProgress)
    fun onInstallComplete(result: FirmwareInstallResult)
}
object PlaudDeviceAgent {
    var connected = true
    var callback: FirmwareUpdateCallback? = null
    fun isConnected() = connected
    fun downloadFirmware(info: FirmwareUpdateInfo, observer: FirmwareUpdateCallback) {
        check(info.hasUpdate)
        callback = observer
    }
}
interface Starter { fun startFirmwareUpdate() }
class Manager(private val publish: (FirmwareUpdateUiState) -> Unit): Starter {
    var pendingUpdateInfo: FirmwareUpdateInfo? = null
    private var suppressAutoReconnect = false
    private val _firmwareProgress = Box()
    class Box(var value: Float? = null)
    val states = mutableListOf<FirmwareUpdateUiState.Phase>()
    private fun emitFirmwareState(progress: Float, phase: FirmwareUpdateUiState.Phase, message: String, error: String? = null) {
        _firmwareProgress.value = progress
        states += phase
        publish(FirmwareUpdateUiState(progress, phase, message, error))
    }
    private fun installFirmware(file: File, info: FirmwareUpdateInfo) {
        error("No installation expected: ${file.name}, ${info.hasUpdate}")
    }
    START
}
object Color { const val BLACK = 0 }
object R {
    object string {
        const val firmware_restarting_desc = 1
        const val firmware_failed_desc = 2
        const val firmware_no_update_desc = 3
    }
}
class Label(var text: String = "")
class Binding {
    val percentLabel = Label()
    val statusLabel = Label()
    val descriptionLabel = Label("Initial updating text")
}
class Segment(var background: Int = 0)
class Sheet {
    private var sawFreshState = false
    var isCancelable = false
    val binding = Binding()
    val totalSegments = 30
    val segments = List(totalSegments) { Segment() }
    var terminalAction: String? = null
    private val EMPTY_COLOR = 1
    private fun getString(id: Int) = id.toString()
    private fun makeSegmentDrawable(color: Int) = color
    private fun awaitReconnectThenDismiss() { terminalAction = "reconnect" }
    private fun showFailureAlertThenDismiss(message: String?) { terminalAction = "failure: $message" }
    private fun dismissAfterDelay() { terminalAction = "dismiss" }
    fun receive(state: FirmwareUpdateUiState) { render(state) }
    RENDER
}
fun main() {
    val disconnected = Sheet()
    val disconnectedManager = Manager(disconnected::receive)
    PlaudDeviceAgent.connected = false
    disconnectedManager.startFirmwareUpdate()
    check(disconnectedManager.states.single() == FirmwareUpdateUiState.Phase.FAILED)
    check(!disconnected.isCancelable && disconnected.terminalAction == null)
    println("PASS immediate device-disconnected failure reaches the sheet but is not rendered")

    val noUpdate = Sheet()
    val noUpdateManager = Manager(noUpdate::receive)
    PlaudDeviceAgent.connected = true
    noUpdateManager.startFirmwareUpdate()
    check(noUpdateManager.states.single() == FirmwareUpdateUiState.Phase.NO_UPDATE)
    check(!noUpdate.isCancelable && noUpdate.terminalAction == null)
    println("PASS immediate no-update result is ignored and leaves dismissal blocked")

    val afterProgress = Sheet()
    val manager = Manager(afterProgress::receive)
    manager.pendingUpdateInfo = FirmwareUpdateInfo(true)
    manager.startFirmwareUpdate()
    check(manager.states.single() == FirmwareUpdateUiState.Phase.DOWNLOADING)
    PlaudDeviceAgent.callback!!.onDownloadComplete(FirmwareDownloadResult(false, null, "Synthetic failure"))
    check(afterProgress.isCancelable && afterProgress.terminalAction == "failure: Synthetic failure")
    println("PASS download failure after an active state is rendered and permits dismissal")

    val restored = Sheet()
    restored.receive(FirmwareUpdateUiState(1.0f, FirmwareUpdateUiState.Phase.COMPLETED, "Complete"))
    check(!restored.isCancelable && restored.terminalAction == null)
    println("PASS a reconstructed sheet ignores a replayed completion if no active phase is received")
}
"""

with tempfile.TemporaryDirectory() as work:
    directory = Path(work)
    fixture = directory / "Replay.kt"
    fixture.write_text(harness.replace("    START", method(manager, "    override fun startFirmwareUpdate()"))
                               .replace("    RENDER", method(sheet, "    private fun render(state:")))
    output = directory / "replay.jar"
    stdlib = jars / "kotlin-stdlib-1.9.24.jar"
    subprocess.run([
        "java", "-cp", f"{jars}/*", "org.jetbrains.kotlin.cli.jvm.K2JVMCompiler",
        "-no-stdlib", "-no-reflect", "-classpath", str(stdlib), "-d", str(output),
        str(fixture), str(src / "models/FirmwareUpdateUiState.kt"),
    ], check=True)
    subprocess.run(["java", "-cp", f"{output}:{stdlib}", "com.plaud.template.models.ReplayKt"], check=True)
