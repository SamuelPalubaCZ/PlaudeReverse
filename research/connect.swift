import Foundation
import CoreBluetooth
setbuf(stdout,nil)
final class Link: NSObject, CBCentralManagerDelegate, CBPeripheralDelegate {
    let service = CBUUID(string:"FD44")
    var candidates = [UUID:CBPeripheral]()
    var target: CBPeripheral?
    func centralManagerDidUpdateState(_ c:CBCentralManager) {
        print("Bluetooth state",c.state.rawValue)
        if c.state == .poweredOn { c.scanForPeripherals(withServices:nil) }
    }
    func centralManager(_ c:CBCentralManager,didDiscover p:CBPeripheral,advertisementData a:[String:Any],rssi:NSNumber) {
        let data = a[CBAdvertisementDataServiceDataKey] as? [CBUUID:Data]
        guard data?[service]?.count == 21, a[CBAdvertisementDataIsConnectable] as? Bool == true else { return }
        if candidates[p.identifier] == nil { print("FD44",rssi) }
        candidates[p.identifier] = p
    }
    func centralManager(_ c:CBCentralManager,didConnect p:CBPeripheral) {
        print("Connected",p.state == .connected)
        p.delegate = self
        p.discoverServices(nil)
    }
    func peripheral(_ p:CBPeripheral,didDiscoverServices error:Error?) {
        print("Services",p.services?.map{$0.uuid.uuidString} ?? [])
        print("FD44 present",p.services?.contains{$0.uuid == service} == true,error?.localizedDescription ?? "")
    }
    func centralManager(_ c:CBCentralManager,didFailToConnect p:CBPeripheral,error:Error?) { print("Failed",error?.localizedDescription ?? "") }
    func centralManager(_ c:CBCentralManager,didDisconnectPeripheral p:CBPeripheral,error:Error?) { print("Disconnected",error?.localizedDescription ?? "") }
}
let link = Link()
let central = CBCentralManager(delegate:link,queue:nil)
RunLoop.main.run(until:Date().addingTimeInterval(6))
central.stopScan()
guard link.candidates.count == 1, let p = link.candidates.values.first else { print("Matches",link.candidates.count); exit(1) }
link.target = p
central.connect(p)
RunLoop.main.run(until:Date().addingTimeInterval(8))
print("Still connected",p.state == .connected)
let deadline = Date().addingTimeInterval(60)
while p.state == .connected && Date() < deadline { RunLoop.main.run(until:Date().addingTimeInterval(1)) }
central.cancelPeripheralConnection(p)
