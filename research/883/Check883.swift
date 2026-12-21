// macOS. Matches advertisements and optionally inventories GATT. Never prints device identifiers.
import Foundation
import CoreBluetooth

enum Match: Equatable { case target, other, unknown }
func classify(_ data: Data) -> Match {
    let a = Array(data)
    guard a.count >= 24, a[0] == 0x5d, a[1] == 0, a[2] == 2,
          a[3] == 0x73, a[4] == 3, a[5] == 4, a[6] == 0x56,
          a[10] == 8, a[11] == 0x88, a[12] >> 4 == 3, a[19] == 0x44 else { return .unknown }
    return Array(a[7...9]) == [6,1,1] && a[20] == 22 && a[21] == 0 ? .target : .other
}
func describePnPID(_ data: Data?) -> String {
    guard let data, data.count == 7 else { return "neočekávaná délka PnP ID" }
    let bytes = Array(data)
    let namespace: String
    switch bytes[0] {
    case 1: namespace = "Bluetooth SIG"
    case 2: namespace = "USB-IF"
    default: return String(format: "nepodporovaný zdroj identifikace 0x%02x", bytes[0])
    }
    let fields = stride(from: 1, to: 7, by: 2).map {
        (Int(bytes[$0 + 1]) << 8) | Int(bytes[$0])
    }
    return String(format: "%@ výrobce=%04x produkt=%04x verze=%04x",
                  namespace, fields[0], fields[1], fields[2])
}

func radioLevel(_ value: NSNumber?, in range: ClosedRange<Int>) -> Int? {
    guard let value else { return nil }
    let level = value.intValue
    return range.contains(level) ? level : nil
}

// RSSI reports reserve +127 for unavailable. The advertised Tx Power AD field has its own range.
let rssiRange = -127...20
let advertisedPowerRange = -127...127

func signalSummary(_ samples: [Int]) -> String? {
    let sorted = samples.sorted()
    guard let low = sorted.first, let high = sorted.last else { return nil }
    let middle = sorted.count / 2
    let median = sorted.count.isMultiple(of: 2)
        ? Double(sorted[middle - 1] + sorted[middle]) / 2
        : Double(sorted[middle])
    return String(format: "min %d, medián %.1f, max %d dBm", low, median, high)
}

func arrivalSummary(_ arrivals: [TimeInterval]) -> (median: Double, longest: Double, span: Double)? {
    guard let first = arrivals.first, let last = arrivals.last, arrivals.count >= 2 else { return nil }
    let gaps = zip(arrivals.dropFirst(), arrivals).map { $0 - $1 }.sorted()
    let middle = gaps.count / 2
    let median = gaps.count.isMultiple(of: 2) ? (gaps[middle - 1] + gaps[middle]) / 2 : gaps[middle]
    return (median, gaps[gaps.count - 1], last - first)
}

struct AdvertisementFields {
    let connectable: Bool?
    let services: [CBUUID]
    let servicesWithData: Set<CBUUID>
    let overflowServices: [CBUUID]
    let solicitedServices: [CBUUID]
    let hasLocalName: Bool
    let matchesOpenPlodName: Bool
    let advertisesOpenPlodService: Bool

    init(_ data: [String: Any]) {
        connectable = (data[CBAdvertisementDataIsConnectable] as? NSNumber)?.boolValue
        services = data[CBAdvertisementDataServiceUUIDsKey] as? [CBUUID] ?? []
        let serviceData = data[CBAdvertisementDataServiceDataKey] as? [CBUUID: Data] ?? [:]
        servicesWithData = Set(serviceData.keys)
        overflowServices = data[CBAdvertisementDataOverflowServiceUUIDsKey] as? [CBUUID] ?? []
        solicitedServices = data[CBAdvertisementDataSolicitedServiceUUIDsKey] as? [CBUUID] ?? []
        let localName = data[CBAdvertisementDataLocalNameKey] as? String ?? ""
        hasLocalName = !localName.isEmpty
        let asciiLower = localName.utf8.map { (65...90).contains($0) ? $0 + 32 : $0 }
        matchesOpenPlodName = String(decoding: asciiLower, as: UTF8.self).contains("plaud")
        advertisesOpenPlodService = services.contains {
            $0.uuidString == "1910" || $0.uuidString == "00001910-0000-1000-8000-00805F9B34FB"
        }
    }
}

struct AdvertisementIdentityCounts {
    // Keep the advertised serial bytes and system identifiers inside this scan only.
    private var peripheralsByIdentity: [Data: Set<UUID>] = [:]

    mutating func recordTarget(_ manufacturerData: Data, peripheralID: UUID) {
        // The caller has already checked the target layout and length.
        let identity = Data(manufacturerData.dropFirst(11).prefix(8))
        peripheralsByIdentity[identity, default: []].insert(peripheralID)
    }

    var distinctCount: Int { peripheralsByIdentity.count }

    var sharedCount: Int {
        peripheralsByIdentity.values.filter { $0.count > 1 }.count
    }
}

if CommandLine.arguments.contains("--test") {
    let example: [UInt8] = [93,0,2,115,3,4,86,6,1,1,8,136,48,0,0,0,0,0,0,68,22,0,4,1]
    precondition(classify(Data(example)) == .target)
    for i in 0..<example.count { precondition(classify(Data(example.prefix(i))) == .unknown) }
    for i in [0,1,2,3,4,5,6,10,11,12,19] {
        var b = example; b[i] ^= 0xff; precondition(classify(Data(b)) == .unknown)
    }
    for i in [7,8,9,20,21] {
        var b = example; b[i] ^= 1; precondition(classify(Data(b)) == .other)
    }
    let firstPeripheral = UUID()
    let secondPeripheral = UUID()
    var identities = AdvertisementIdentityCounts()
    identities.recordTarget(Data(example), peripheralID: firstPeripheral)
    identities.recordTarget(Data(example), peripheralID: firstPeripheral)
    precondition(identities.distinctCount == 1 && identities.sharedCount == 0)
    var changedTrailingField = example
    changedTrailingField[23] ^= 1
    identities.recordTarget(Data(changedTrailingField), peripheralID: secondPeripheral)
    precondition(identities.distinctCount == 1 && identities.sharedCount == 1)
    var otherIdentity = example
    otherIdentity[18] ^= 1
    identities.recordTarget(Data(otherIdentity), peripheralID: secondPeripheral)
    precondition(identities.distinctCount == 2 && identities.sharedCount == 1)
    print("OK: 3 syntetické kontroly shody identifikace výrobce mezi periferiemi")
    precondition(describePnPID(Data([1, 0x34, 0x12, 0x78, 0x56, 0, 1]))
                 == "Bluetooth SIG výrobce=1234 produkt=5678 verze=0100")
    precondition(describePnPID(Data([2, 0xba, 0x0d, 0, 1, 3, 0]))
                 == "USB-IF výrobce=0dba produkt=0100 verze=0003")
    precondition(describePnPID(Data(repeating: 0, count: 7))
                 == "nepodporovaný zdroj identifikace 0x00")
    precondition(describePnPID(Data(repeating: 0, count: 6)) == "neočekávaná délka PnP ID")
    print("OK: kontroly profilu a 4 syntetické kontroly PnP ID")
    precondition(radioLevel(nil, in: rssiRange) == nil)
    precondition(radioLevel(NSNumber(value: 127), in: rssiRange) == nil)
    precondition(radioLevel(NSNumber(value: -65), in: rssiRange) == -65)
    precondition(radioLevel(NSNumber(value: 4), in: advertisedPowerRange) == 4)
    precondition(radioLevel(NSNumber(value: 21), in: advertisedPowerRange) == 21)
    precondition(signalSummary([]) == nil)
    precondition(signalSummary([-65, -62, -60]) == "min -65, medián -62.0, max -60 dBm")
    precondition(signalSummary([-62, -65]) == "min -65, medián -63.5, max -62 dBm")
    print("OK: 8 syntetických kontrol RSSI, vysílacího výkonu a mediánu")
    let a = CBUUID(string: "1910"), b = CBUUID(string: "504C")
    let empty = AdvertisementFields([:])
    precondition(empty.connectable == nil && !empty.hasLocalName && empty.servicesWithData.isEmpty)
    let flags = AdvertisementFields([
        CBAdvertisementDataIsConnectable: NSNumber(value: false),
        CBAdvertisementDataServiceUUIDsKey: [a],
        CBAdvertisementDataServiceDataKey: [b: Data([1])],
        CBAdvertisementDataOverflowServiceUUIDsKey: [b],
        CBAdvertisementDataSolicitedServiceUUIDsKey: [a],
        CBAdvertisementDataLocalNameKey: "TEST",
    ])
    precondition(flags.connectable == false && flags.hasLocalName)
    precondition(flags.services == [a] && flags.servicesWithData == [b])
    precondition(flags.overflowServices == [b] && flags.solicitedServices == [a])
    print("OK: 4 syntetické kontroly připojitelnosti a samostatných polí oznámení")
    let shortOnly = AdvertisementFields([CBAdvertisementDataServiceUUIDsKey: [b]])
    let nameOnly = AdvertisementFields([CBAdvertisementDataLocalNameKey: "Demo PLaUD recording"])
    let longService = AdvertisementFields([
        CBAdvertisementDataServiceUUIDsKey: [CBUUID(string: "00001910-0000-1000-8000-00805F9B34FB")],
    ])
    precondition(!shortOnly.matchesOpenPlodName && !shortOnly.advertisesOpenPlodService)
    precondition(nameOnly.matchesOpenPlodName && !nameOnly.advertisesOpenPlodService)
    precondition(!flags.matchesOpenPlodName && flags.advertisesOpenPlodService)
    precondition(longService.advertisesOpenPlodService)
    print("OK: 4 syntetické kontroly vstupních podmínek skenu OpenPlod")
    precondition(arrivalSummary([]) == nil && arrivalSummary([12]) == nil)
    if let timing = arrivalSummary([12, 14, 18]) {
        precondition(timing.median == 3 && timing.longest == 4 && timing.span == 6)
    } else {
        preconditionFailure("missing timing summary")
    }
    print("OK: 3 syntetické kontroly časování doručených hlášení")
    exit(0)
}
let inspectGatt = CommandLine.arguments.contains("--gatt")
let observeReports = CommandLine.arguments.contains("--observe")
guard inspectGatt || observeReports || CommandLine.arguments.contains("--listen") else {
    print("Zvol --test, --listen, --observe nebo --gatt"); exit(2)
}
let observationSeconds: Int
if let position = CommandLine.arguments.firstIndex(of: "--observe-seconds") {
    let value = CommandLine.arguments.dropFirst(position + 1).first.flatMap { Int($0) }
    guard observeReports, !inspectGatt, let value, (1...300).contains(value) else {
        print("--observe-seconds vyžaduje --observe a celé číslo od 1 do 300.")
        exit(2)
    }
    observationSeconds = value
} else {
    observationSeconds = 18
}
let serviceFilter: CBUUID?
if let position = CommandLine.arguments.firstIndex(of: "--service") {
    let value = CommandLine.arguments.dropFirst(position + 1).first?.uppercased()
    guard observeReports, !inspectGatt, let value, ["1910", "504C"].contains(value) else {
        print("--service vyžaduje --observe a hodnotu 1910 nebo 504C.")
        exit(2)
    }
    serviceFilter = CBUUID(string: value)
} else {
    serviceFilter = nil
}
guard CBManager.authorization == .allowedAlways else {
    print("Bez existujícího oprávnění Bluetooth. Měření neproběhlo."); exit(3)
}
struct AdvertisementGroup {
    let order: Int
    var arrivals: [TimeInterval] = []
    var rssi: [Int] = []
    var serviceUUIDs: Set<String> = []
    var nameMatches = 0
    var service1910Reports = 0

    mutating func record(_ fields: AdvertisementFields, level: Int?, at time: TimeInterval) {
        arrivals.append(time)
        if let level { rssi.append(level) }
        serviceUUIDs.formUnion(fields.services.map(\.uuidString))
        if fields.matchesOpenPlodName { nameMatches += 1 }
        if fields.advertisesOpenPlodService { service1910Reports += 1 }
    }
}

final class Observer: NSObject, CBCentralManagerDelegate {
    var started = false, found = false, other = false
    var candidates: [UUID: CBPeripheral] = [:]
    var groups: [UUID: AdvertisementGroup] = [:]
    var identities = AdvertisementIdentityCounts()
    var reportCount = 0
    var callbackCount = 0
    var callbacksWithoutManufacturerData = 0
    var connectableReports = 0, nonConnectableReports = 0, reportsWithoutConnectable = 0
    var advertisedServices: Set<String> = []
    var reportsWithServiceUUIDs = 0
    var reportsWithServiceData = 0, reportsWithLocalName = 0
    var reportsMatchingOpenPlodName = 0, reportsWithOpenPlodService = 0, reportsPassingOpenPlodFilter = 0
    var servicesWithData: Set<String> = []
    var overflowServices: Set<String> = [], solicitedServices: Set<String> = []
    var reportRSSI: [Int] = []
    var advertisedTxPower: [Int] = []
    var reportArrivals: [TimeInterval] = []
    func centralManagerDidUpdateState(_ central: CBCentralManager) {
        guard central.state == .poweredOn else { return }
        started = true
        central.scanForPeripherals(withServices:serviceFilter.map { [$0] }, options:[CBCentralManagerScanOptionAllowDuplicatesKey:true])
    }
    func centralManager(_ central: CBCentralManager, didDiscover peripheral: CBPeripheral,
                        advertisementData: [String:Any], rssi RSSI:NSNumber) {
        if observeReports { callbackCount += 1 }
        guard let data = advertisementData[CBAdvertisementDataManufacturerDataKey] as? Data else {
            if observeReports { callbacksWithoutManufacturerData += 1 }
            return
        }
        switch classify(data) {
        case .target:
            found = true
            let fields = AdvertisementFields(advertisementData)
            if observeReports {
                let arrival = ProcessInfo.processInfo.systemUptime
                let level = radioLevel(RSSI, in: rssiRange)
                let nextGroupOrder = groups.count + 1
                groups[peripheral.identifier, default: AdvertisementGroup(order: nextGroupOrder)]
                    .record(fields, level: level, at: arrival)
                identities.recordTarget(data, peripheralID: peripheral.identifier)
                reportCount += 1
                if let level { reportRSSI.append(level) }
                if let power = radioLevel(
                    advertisementData[CBAdvertisementDataTxPowerLevelKey] as? NSNumber,
                    in: advertisedPowerRange
                ) {
                    advertisedTxPower.append(power)
                }
                if !fields.services.isEmpty {
                    reportsWithServiceUUIDs += 1
                    advertisedServices.formUnion(fields.services.map(\.uuidString))
                }
                if !fields.servicesWithData.isEmpty {
                    reportsWithServiceData += 1
                    servicesWithData.formUnion(fields.servicesWithData.map(\.uuidString))
                }
                if fields.hasLocalName { reportsWithLocalName += 1 }
                if fields.matchesOpenPlodName { reportsMatchingOpenPlodName += 1 }
                if fields.advertisesOpenPlodService { reportsWithOpenPlodService += 1 }
                if fields.matchesOpenPlodName || fields.advertisesOpenPlodService { reportsPassingOpenPlodFilter += 1 }
                overflowServices.formUnion(fields.overflowServices.map(\.uuidString))
                solicitedServices.formUnion(fields.solicitedServices.map(\.uuidString))
                switch fields.connectable {
                case true?: connectableReports += 1
                case false?: nonConnectableReports += 1
                case nil: reportsWithoutConnectable += 1
                }
                reportArrivals.append(arrival)
            }
            if fields.connectable == true {
                candidates[peripheral.identifier] = peripheral
            }
        case .other: other = true
        case .unknown: break
        }
    }
}
let observer = Observer()
let start = ProcessInfo.processInfo.systemUptime
let central = CBCentralManager(delegate:observer,queue:nil,options:[CBCentralManagerOptionShowPowerAlertKey:false])
let end = start + TimeInterval(observationSeconds)
while (inspectGatt || observeReports || !observer.found) && ProcessInfo.processInfo.systemUptime < end {
    let remaining = end - ProcessInfo.processInfo.systemUptime
    RunLoop.main.run(until: Date().addingTimeInterval(min(0.25, max(0, remaining))))
}
if central.isScanning { central.stopScan() }
if observer.found { print("V okolí zachyceno 883 / V1.1.6 / protokol 22. Vlastnictví nelze určit.") }
else if observer.other { print("Zachyceno 883 s odlišnou verzí. Cílová kombinace nepotvrzena.") }
else { print(observer.started ? "Bez rozpoznané shody. Výsledek neprůkazný." : "Bluetooth nebylo dostupné.") }

if observeReports {
    print("Filtr CoreBluetooth: \(serviceFilter?.uuidString ?? "(bez filtru)")")
    print("Všechna hlášení: \(observer.callbackCount), z toho \(observer.callbacksWithoutManufacturerData) bez identifikačních dat výrobce.")
    print("Pozorování BLE: \(observationSeconds) s, \(observer.groups.count) odpovídajících identifikátorů periferií, \(observer.reportCount) hlášení CoreBluetooth.")
    print("Identifikace výrobce v hlášeních cíle: \(observer.identities.distinctCount) různých, \(observer.identities.sharedCount) pod více identifikátory CoreBluetooth.")
    for group in observer.groups.values.sorted(by: { $0.order < $1.order }) {
        guard let first = group.arrivals.first, let last = group.arrivals.last else { continue }
        let period = String(format: "%.2f–%.2f", first - start, last - start)
        let services = group.serviceUUIDs.sorted().joined(separator: ", ")
        let signal = signalSummary(group.rssi) ?? "bez údaje"
        print("Skupina \(group.order): \(group.arrivals.count) hlášení, rozsah \(period) s, služby [\(services)], název pro OpenPlod \(group.nameMatches), 1910 \(group.service1910Reports), RSSI \(signal).")
    }
    if observationSeconds > 18 {
        for offset in stride(from: 0, to: observationSeconds, by: 15) {
            let upper = min(offset + 15, observationSeconds)
            let count = observer.reportArrivals.filter {
                let elapsed = $0 - start
                return elapsed >= TimeInterval(offset) && elapsed < TimeInterval(upper)
            }.count
            print("Okno \(offset)–\(upper) s: \(count) odpovídajících hlášení.")
        }
    }
    if observer.reportCount > 0 {
        print("Připojitelnost z oznámení: \(observer.connectableReports) ano, \(observer.nonConnectableReports) ne, \(observer.reportsWithoutConnectable) bez údaje.")
        let services = observer.advertisedServices.sorted().joined(separator: ", ")
        print("Hlášení se seznamem služeb: \(observer.reportsWithServiceUUIDs)/\(observer.reportCount). UUID služeb: \(services.isEmpty ? "(žádné)" : services).")
        let serviceData = observer.servicesWithData.sorted().joined(separator: ", ")
        print("Hlášení s daty služeb: \(observer.reportsWithServiceData)/\(observer.reportCount). UUID s daty: \(serviceData.isEmpty ? "(žádné)" : serviceData).")
        let overflow = observer.overflowServices.sorted().joined(separator: ", ")
        let solicited = observer.solicitedServices.sorted().joined(separator: ", ")
        print("UUID v poli overflow: \(overflow.isEmpty ? "(žádné)" : overflow). Vyžádané UUID: \(solicited.isEmpty ? "(žádné)" : solicited).")
        print("Hlášení s místním názvem: \(observer.reportsWithLocalName)/\(observer.reportCount).")
        print("Podmínky filtru OpenPlod z oznámení: název \(observer.reportsMatchingOpenPlodName)/\(observer.reportCount), služba 1910 \(observer.reportsWithOpenPlodService)/\(observer.reportCount), alespoň jedna \(observer.reportsPassingOpenPlodFilter)/\(observer.reportCount).")
        print("RSSI při skenu: \(observer.reportRSSI.count)/\(observer.reportCount) platných hodnot, \(signalSummary(observer.reportRSSI) ?? "bez měření").")
        print("Tx Power v oznámení: \(observer.advertisedTxPower.count)/\(observer.reportCount) platných hodnot, \(signalSummary(observer.advertisedTxPower) ?? "neuváděno").")
    }
    if observer.groups.count == 1, let timing = arrivalSummary(observer.reportArrivals) {
        print(String(format: "Rozestupy hlášení macOS: medián %.0f ms, nejdelší %.0f ms; první až poslední hlášení %.0f ms.",
                     timing.median * 1000, timing.longest * 1000, timing.span * 1000))
    }
    exit(0)
}

// Standard SIG characteristics only. Diagnostic inventories include UUIDs and
// permissions for all services, with no reads of vendor-specific values.
final class GattInventory: NSObject, CBCentralManagerDelegate, CBPeripheralDelegate {
    private let publicReads: [String: Set<String>] = [
        "180A": ["2A24", "2A26", "2A27", "2A28", "2A29", "2A50"],
        "180F": ["2A19"],
        "1800": ["2A01"],
        "1804": ["2A07"]
    ]
    private var pendingServices = 0
    private var pendingReads = 0
    var finished = false
    var connected = false

    func centralManagerDidUpdateState(_ central: CBCentralManager) {
        if central.state != .poweredOn { finished = true }
    }

    func centralManager(_ central: CBCentralManager, didConnect peripheral: CBPeripheral) {
        connected = true
        print("BLE spojení navázáno.")
        peripheral.delegate = self
        peripheral.discoverServices(nil)
    }

    func centralManager(
        _ central: CBCentralManager, didFailToConnect peripheral: CBPeripheral, error: Error?
    ) {
        print("BLE připojení selhalo. Kód: \(error.map { ($0 as NSError).code } ?? 0)")
        finished = true
    }

    func centralManager(
        _ central: CBCentralManager, didDisconnectPeripheral peripheral: CBPeripheral, error: Error?
    ) {
        if !finished { print("BLE spojení skončilo před dokončením inventury.") }
        finished = true
    }

    func peripheral(_ peripheral: CBPeripheral, didDiscoverServices error: Error?) {
        guard error == nil, let services = peripheral.services else {
            print("Výpis služeb selhal.")
            finished = true
            return
        }
        pendingServices = services.count
        let withResponse = peripheral.maximumWriteValueLength(for: .withResponse)
        let withoutResponse = peripheral.maximumWriteValueLength(for: .withoutResponse)
        print("CoreBluetooth maximum zápisu: s odpovědí \(withResponse) B, bez odpovědi \(withoutResponse) B")
        print("GATT služby: \(services.map { $0.uuid.uuidString }.sorted().joined(separator: ", "))")
        for service in services { peripheral.discoverCharacteristics(nil, for: service) }
        finishWhenIdle()
    }

    func peripheral(
        _ peripheral: CBPeripheral, didDiscoverCharacteristicsFor service: CBService, error: Error?
    ) {
        pendingServices -= 1
        if let error {
            print("Výpis charakteristik \(service.uuid.uuidString) selhal: \((error as NSError).code)")
        }
        for item in service.characteristics ?? [] {
            let serviceID = service.uuid.uuidString
            let itemID = item.uuid.uuidString
            print("GATT \(serviceID) / \(itemID), vlastnosti 0x\(String(item.properties.rawValue, radix: 16))")
            if publicReads[serviceID]?.contains(itemID) == true && item.properties.contains(.read) {
                pendingReads += 1
                peripheral.readValue(for: item)
            }
        }
        finishWhenIdle()
    }

    func peripheral(
        _ peripheral: CBPeripheral, didUpdateValueFor item: CBCharacteristic, error: Error?
    ) {
        pendingReads -= 1
        let id = item.uuid.uuidString
        if let error {
            print("Standardní čtení \(id) selhalo: \((error as NSError).code)")
        } else if id == "2A50" {
            print("PnP ID: \(describePnPID(item.value))")
        } else if let value = item.value, id == "2A19", value.count == 1, let level = value.first {
            print("Baterie: \(level) %")
        } else if let value = item.value, id == "2A07", value.count == 1, let raw = value.first {
            let tx = Int8(bitPattern: raw)
            print("Hlášený výkon vysílače: \(tx == 127 ? "není k dispozici" : "\(tx) dBm")")
        } else if let value = item.value, id == "2A01", value.count == 2 {
            print("Appearance: 0x\(value.reversed().map { String(format: "%02x", $0) }.joined())")
        } else if let value = item.value, let decoded = String(data: value.prefix(80), encoding: .utf8) {
            let sanitized = decoded.filter { $0.isLetter || $0.isNumber || " ._+-".contains($0) }
            print("Standardní údaj \(id): \(sanitized.isEmpty ? "(prázdný text)" : sanitized)")
        } else {
            print("Standardní údaj \(id): neočekávaný formát")
        }
        finishWhenIdle()
    }

    private func finishWhenIdle() {
        if pendingServices == 0 && pendingReads == 0 { finished = true }
    }
}

if inspectGatt {
    guard observer.candidates.count == 1, let recorder = observer.candidates.values.first else {
        print("Připojitelní kandidáti: \(observer.candidates.count). Inventura vyžaduje jedinou shodu.")
        exit(0)
    }
    let inventory = GattInventory()
    central.delegate = inventory
    central.connect(recorder, options: nil)
    let deadline = Date().addingTimeInterval(18)
    while !inventory.finished && Date() < deadline {
        RunLoop.main.run(until: Date().addingTimeInterval(0.25))
    }
    if !inventory.finished {
        print(inventory.connected ? "Časový limit při inventuře GATT." : "Časový limit při navazování spojení.")
    }
    central.cancelPeripheralConnection(recorder)
}
