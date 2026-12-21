"""Replay selected Offscribe restoration callbacks without an iPhone or recorder."""
from pathlib import Path
import subprocess
import sys
import tempfile

repo = Path(sys.argv[1]) / "iosApp/Offscribe/Plaud"
bluetooth = (repo / "PlaudBluetooth.swift").read_text()
model = (repo / "PlaudModel.swift").read_text()

def section(source, start, end):
    offset = source.index(start)
    return source[offset:source.index(end, offset)]

connect = section(bluetooth, "    func connect(_ recorder:", "    func disconnect()")
callbacks = section(bluetooth, "    func centralManager(_ central: CBCentralManager, willRestoreState",
                    "    func centralManager(_ central: CBCentralManager, didFailToConnect")
restored = section(model, "    private func restored(", "    /// Waits for the recorder")

harness = r"""
import Foundation

let CBCentralManagerRestoredStatePeripheralsKey = "peripherals"
enum State { case poweredOn }
struct FoundRecorder { let id: UUID }
struct CallbackPlaudLink {}
struct SpeechToTextError: Error { let message: String }

@MainActor final class CBPeripheral {
    let identifier = UUID()
    var delegate: PlaudBluetooth?
    let alreadyConnected: Bool
    var discoveries: [[String]] = []
    init(alreadyConnected: Bool = false) { self.alreadyConnected = alreadyConnected }
    func discoverServices(_ services: [String]) { discoveries.append(services) }
}

@MainActor final class CBCentralManager {
    let state: State = .poweredOn
    var connectCalls: [UUID] = []
    var retrieveCalls = 0
    func retrievePeripherals(withIdentifiers ids: [UUID]) -> [CBPeripheral] {
        retrieveCalls += 1
        return []
    }
    func connect(_ peripheral: CBPeripheral) { connectCalls.append(peripheral.identifier) }
}

@MainActor final class PlaudBluetooth {
    static let service = "1910"
    final class Connection {
        let peripheral: CBPeripheral
        var timeout: Bool?
        var setup: CheckedContinuation<CallbackPlaudLink, Error>?
        init(peripheral: CBPeripheral) { self.peripheral = peripheral }
    }
    var manager: CBCentralManager? = CBCentralManager()
    var peripherals: [UUID: CBPeripheral] = [:]
    var connection: Connection?
    var onRestore: (([UUID]) -> Void)?
    var timeouts = 0
    var readyWaits = 0
    func waitUntilReady() async -> State { readyWaits += 1; return .poweredOn }
    func stopScan() {}
    func disconnect() {
        connection?.setup?.resume(throwing: CancellationError())
        connection = nil
    }
    func armSetupTimeout(_ connection: Connection) { timeouts += 1; connection.timeout = true }
"""

tests = r"""
}

@MainActor final class Model {
    struct AutoSync { let address: String }
    var autoSync: AutoSync?
    var arms = 0
    func armAutoSync() { arms += 1 }
    func receive(_ ids: [UUID]) { restored(ids) }
"""

main = r"""
}

@main struct Replay {
    @MainActor static func main() async {
        let bluetooth = PlaudBluetooth()
        let manager = bluetooth.manager!
        let recorder = CBPeripheral(alreadyConnected: true)
        let foreign = CBPeripheral()
        let model = Model()
        model.autoSync = .init(address: recorder.identifier.uuidString)
        bluetooth.onRestore = { ids in model.receive(ids) }
        bluetooth.centralManager(manager, willRestoreState: [CBCentralManagerRestoredStatePeripheralsKey: [foreign]])
        while bluetooth.readyWaits < 1 { await Task.yield() }
        precondition(model.arms == 0)
        bluetooth.centralManager(manager, willRestoreState: [CBCentralManagerRestoredStatePeripheralsKey: [foreign, recorder]])
        while bluetooth.readyWaits < 2 { await Task.yield() }
        precondition(model.arms == 1 && bluetooth.peripherals[recorder.identifier] === recorder)
        print("PASS model arms only when the restored list includes the saved identifier")

        bluetooth.centralManager(manager, didConnect: recorder)
        precondition(recorder.discoveries.isEmpty)
        print("PASS connection callback without an active setup starts no service discovery")

        let connectTask = Task {
            try await bluetooth.connect(FoundRecorder(id: recorder.identifier), waitForever: true)
        }
        while manager.connectCalls.isEmpty { await Task.yield() }
        precondition(recorder.alreadyConnected && recorder.delegate === bluetooth)
        precondition(manager.retrieveCalls == 0 && manager.connectCalls == [recorder.identifier])
        precondition(bluetooth.timeouts == 0 && recorder.discoveries.isEmpty)
        print("PASS restored peripheral is reused and requested again, without direct discovery or a setup timer")

        bluetooth.centralManager(manager, didConnect: foreign)
        precondition(bluetooth.timeouts == 0 && foreign.discoveries.isEmpty)
        bluetooth.centralManager(manager, didConnect: recorder)
        precondition(bluetooth.timeouts == 1 && recorder.discoveries == [["1910"]])
        print("PASS matching connection callback starts the timer and service discovery")
        bluetooth.disconnect()
        _ = await connectTask.result
    }
}
"""

with tempfile.TemporaryDirectory() as directory:
    source = Path(directory) / "Replay.swift"
    source.write_text(harness + connect + callbacks + tests + restored + main)
    binary = source.with_suffix("")
    subprocess.run(["swiftc", "-parse-as-library", str(source), "-o", str(binary)], check=True)
    subprocess.run([str(binary)], check=True, timeout=5)
