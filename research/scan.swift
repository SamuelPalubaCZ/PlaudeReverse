import Foundation
import CoreBluetooth
class Scan:NSObject,CBCentralManagerDelegate {
 var manager:CBCentralManager!
 var seen=Set<UUID>()
 var reported=Set<String>()
 func centralManagerDidUpdateState(_ central:CBCentralManager){
 print("state",central.state.rawValue)
 if central.state == .poweredOn { central.scanForPeripherals(withServices:nil,options:[CBCentralManagerScanOptionAllowDuplicatesKey:true]) }
 }
 func centralManager(_ central:CBCentralManager,didDiscover p:CBPeripheral,advertisementData a:[String:Any],rssi:NSNumber){
 seen.insert(p.identifier)
 let name=a[CBAdvertisementDataLocalNameKey] as? String ?? p.name ?? ""
 let services=a[CBAdvertisementDataServiceUUIDsKey] as? [CBUUID] ?? []
 let data=a[CBAdvertisementDataServiceDataKey] as? [CBUUID:Data] ?? [:]
 let ids=Set(services+Array(data.keys)).map{$0.uuidString}
 let plaud=name.lowercased().contains("plaud")
 guard plaud || ids.contains("FD44") else { return }
 let key = p.identifier.uuidString + String(plaud) + ids.sorted().joined(separator:",") + String(describing:a[CBAdvertisementDataIsConnectable])
 if reported.insert(key).inserted {print("name",name.lowercased().contains("note"),"service data lengths",data.values.map{$0.count});print(plaud ? "PLAUD":"candidate",ids,rssi,a[CBAdvertisementDataIsConnectable] ?? "?")}
 }
}
let s=Scan()
s.manager=CBCentralManager(delegate:s,queue:nil)
RunLoop.main.run(until:Date().addingTimeInterval(10))
s.manager.stopScan()
print("total",s.seen.count)
