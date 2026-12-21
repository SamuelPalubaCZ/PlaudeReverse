#!/usr/bin/env swift
import Foundation
import CoreBluetooth
import Security

// Independent BLE diagnostic. No writes, account access or pairing claims.
setbuf(stdout, nil)
let command = CommandLine.arguments.dropFirst().first ?? "help"
if !["scan","connect","check"].contains(command) {
    print("plaud-sptool.swift scan | connect | check\nconnect reads GATT services only. check inspects local framework access.")
    exit(["help","--help","-h"].contains(command) ? 0 : 64)
}
if command == "check" {
    let path = "/System/Library/PrivateFrameworks/FindMyPairing.framework/Versions/A/FindMyPairing"
    if let image = dlopen(path, RTLD_LOCAL | RTLD_NOW) {
        print("FindMyPairing image loaded")
        dlclose(image)
    } else { print("FindMyPairing image unavailable") }
    #if canImport(FindMyPairing)
    print("Swift module visible")
    #else
    print("Swift module unavailable")
    #endif
    if let task = SecTaskCreateFromSelf(nil) {
        for suffix in ["searchpartyd.pairingmanager","searchpartyuseragent.pairingmanager"] {
            let key = "com.apple.icloud." + suffix
            let granted = SecTaskCopyValueForEntitlement(task,key as CFString,nil) as? Bool
            print(suffix, granted == true ? "granted" : "not confirmed")
        }
    }
    print("No Find My registration provider in this client.")
    exit(0)
}

final class Probe: NSObject, CBCentralManagerDelegate, CBPeripheralDelegate {
    let service = CBUUID(string:"FD44")
    var devices = [UUID:CBPeripheral]()
    var named = Set<UUID>()
    var available = Set<UUID>()
    var scanning = true
    var result: Int32?
    func centralManagerDidUpdateState(_ central:CBCentralManager) {
        switch central.state {
        case .poweredOn:
            if scanning {
                central.scanForPeripherals(withServices:[service], options:[CBCentralManagerScanOptionAllowDuplicatesKey:true])
            }
        case .resetting, .unknown: break
        default: print("Bluetooth unavailable",central.state.rawValue); result = 2
        }
    }
    func centralManager(_ central:CBCentralManager,didDiscover p:CBPeripheral,advertisementData a:[String:Any],rssi:NSNumber) {
        guard scanning else { return }
        let id = p.identifier
        let name = (a[CBAdvertisementDataLocalNameKey] as? String ?? p.name ?? "").lowercased()
        if name.contains("plaud") && name.contains("note") { named.insert(id) }
        let data = a[CBAdvertisementDataServiceDataKey] as? [CBUUID:Data]
        if data?[service]?.count == 21 && a[CBAdvertisementDataIsConnectable] as? Bool == true { available.insert(id) }
        if named.contains(id), available.contains(id), devices[id] == nil {
            devices[id] = p
            print("PLAUD Note + FD44, RSSI",rssi)
        }
    }
    func centralManager(_ central:CBCentralManager,didConnect p:CBPeripheral) {
        print("BLE connected. Reading services.")
        p.delegate = self
        p.discoverServices(nil)
    }
    func peripheral(_ p:CBPeripheral,didDiscoverServices error:Error?) {
        if let error { print(error.localizedDescription); result = 4; return }
        let services = p.services ?? []
        print("GATT services",services.count,"FD44 visible",services.contains{$0.uuid == service})
        result = 0
    }
    func centralManager(_ c:CBCentralManager,didFailToConnect p:CBPeripheral,error:Error?) {
        print(error?.localizedDescription ?? "Connection failed"); result = 4
    }
    func centralManager(_ c:CBCentralManager,didDisconnectPeripheral p:CBPeripheral,error:Error?) {
        if result == nil { print("Disconnected before discovery"); result = 4 }
    }
    func wait(_ seconds:Double) {
        let start = ProcessInfo.processInfo.systemUptime
        while result == nil && ProcessInfo.processInfo.systemUptime - start < seconds {
            RunLoop.main.run(until:Date().addingTimeInterval(0.1))
        }
    }
}
let probe = Probe()
let central = CBCentralManager(delegate:probe,queue:nil)
probe.wait(20)
probe.scanning = false
central.stopScan()
if let code = probe.result { exit(code) }
print("Named PLAUD Note:",probe.named.count,"Connectable FD44:",probe.available.count,"Matches:",probe.devices.count)
guard probe.devices.count == 1, let device = probe.devices.values.first else { exit(3) }
if command == "scan" { exit(0) }
central.connect(device)
probe.wait(20)
central.cancelPeripheralConnection(device)
if probe.result == nil { print("BLE timeout") }
print("BLE session released. No Apple Account registration attempted.")
exit(probe.result ?? 4)
