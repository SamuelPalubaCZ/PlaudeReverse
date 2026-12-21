"""Exercise Offscribe's iOS write queue with stand-ins for CoreBluetooth."""
import pathlib
import subprocess
import sys
import tempfile

repo = pathlib.Path(sys.argv[1])
source = (repo / 'iosApp/Offscribe/Plaud/PlaudBluetooth.swift').read_text()
queue = source[source.index('    fileprivate func enqueue('):source.index('    /// `PlaudPacketWriter`')]
start = source.index('    func peripheral(_ peripheral: CBPeripheral, didWriteValueFor')
end = source.index('\n}', start)
callbacks = source[start:end]

stubs = r"""
import Foundation

enum Property { case writeWithoutResponse }
enum WriteType { case withResponse, withoutResponse }

struct CBCharacteristic {
    let properties: Set<Property>
}

final class CBPeripheral {
    let identifier = UUID()
    var canSendWriteWithoutResponse = false
    var writes: [(Data, WriteType)] = []
    func writeValue(_ data: Data, for characteristic: CBCharacteristic, type: WriteType) {
        writes.append((data, type))
    }
}

final class Connection {
    let peripheral = CBPeripheral()
    var link: Int? = 1
    var write: CBCharacteristic?
    var queue: [(Data, (String?) -> Void)] = []
    var awaitingResponse = false
}

final class Client {
    var connection: Connection?
"""
tests = r"""
}
let client = Client()
let without = Connection()
let unconfirmed = CBCharacteristic(properties: [.writeWithoutResponse])
without.write = unconfirmed
client.connection = without
var submitted: [Int] = []
do {
    client.enqueue(Data([1])) { error in precondition(error == nil); submitted.append(1) }
    client.enqueue(Data([2])) { error in precondition(error == nil); submitted.append(2) }
    precondition(without.peripheral.writes.isEmpty && submitted.isEmpty)
    print("PASS backpressure keeps writes pending")
    without.peripheral.canSendWriteWithoutResponse = true
    client.peripheralIsReady(toSendWriteWithoutResponse: CBPeripheral())
    precondition(without.peripheral.writes.isEmpty && submitted.isEmpty)
    print("PASS callback for a different peripheral leaves the queue alone")
    client.peripheralIsReady(toSendWriteWithoutResponse: without.peripheral)
    precondition(without.peripheral.writes.map { $0.0 } == [Data([1]), Data([2])])
    precondition(without.peripheral.writes.allSatisfy { $0.1 == .withoutResponse })
    precondition(submitted == [1, 2])
    print("PASS readiness drains FIFO and completion means submission only")
}

let with = Connection()
let confirmed = CBCharacteristic(properties: [])
with.write = confirmed
client.connection = with
var replies: [String?] = []
client.enqueue(Data([3])) { replies.append($0) }
client.enqueue(Data([4])) { replies.append($0) }
precondition(with.peripheral.writes.count == 1 && replies.isEmpty)
precondition(with.peripheral.writes[0].1 == .withResponse)
print("PASS with-response writes wait one at a time")
client.peripheral(with.peripheral, didWriteValueFor: confirmed, error: nil)
precondition(with.peripheral.writes.map { $0.0 } == [Data([3]), Data([4])])
precondition(replies.count == 1 && replies[0] == nil)
print("PASS successful callback resolves first write and submits second")
client.peripheral(with.peripheral, didWriteValueFor: confirmed, error: NSError(domain: "test", code: 1))
precondition(replies.count == 2 && replies[1] != nil)
precondition(!with.awaitingResponse && with.queue.isEmpty)
print("PASS write error reaches its own completion and releases the queue")
"""
with tempfile.TemporaryDirectory() as directory:
    main = pathlib.Path(directory) / 'main.swift'
    main.write_text(stubs + queue + callbacks + tests)
    binary = main.with_name('run')
    subprocess.run(['swiftc', str(main), '-o', str(binary)], check=True)
    subprocess.run([str(binary)], check=True)
