import Foundation
import Security
import ObjectiveC

// Read-only preflight. Loading an image does not establish a pairing session.
let path = "/System/Library/PrivateFrameworks/FindMyPairing.framework/Versions/A/FindMyPairing"
guard let handle = dlopen(path, RTLD_NOW | RTLD_LOCAL) else {
    print(String(cString: dlerror()))
    exit(1)
}
defer { dlclose(handle) }
print("FindMyPairing loaded")
var count: UInt32 = 0
if let names = objc_copyClassNamesForImage(path, &count) {
    defer { free(names) }
    for i in 0..<Int(count) {
        let name = String(cString: names[i])
        guard let cls = objc_getClass(name) as? AnyClass else { continue }
        for type in [cls, object_getClass(cls)].compactMap({$0}) {
            var n: UInt32 = 0
            guard let methods = class_copyMethodList(type, &n) else { continue }
            defer { free(methods) }
            for j in 0..<Int(n) {
                let selector = NSStringFromSelector(method_getName(methods[j]))
                if selector.lowercased().contains("pair") { print(name, selector) }
            }
        }
    }
}
print("Runtime classes:",count)
guard let task = SecTaskCreateFromSelf(nil) else { exit(1) }
for suffix in ["searchpartyd.pairingmanager","searchpartyuseragent.pairingmanager","searchpartyd.accessorydiscovery"] {
    let key = "com.apple.icloud." + suffix
    var error: Unmanaged<CFError>?
    let value = SecTaskCopyValueForEntitlement(task,key as CFString,&error)
    print(key, value as? Bool == true ? "granted" : "not confirmed")
    if let error { print(error.takeRetainedValue()) }
}
#if canImport(FindMyPairing)
print("Swift module available")
#else
print("Swift module unavailable")
#endif
