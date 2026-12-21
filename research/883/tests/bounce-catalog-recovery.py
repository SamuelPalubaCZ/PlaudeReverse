"""Run Bounce's catalog startup and save logic on synthetic local files."""
from pathlib import Path
import subprocess
import sys
import tempfile

repo = Path(sys.argv[1])
source = (repo / "app/Bounce/Storage/RecordingStore.swift").read_text()


def section(start, end):
    return source[source.index(start):source.index(end)]


startup = section("    private init()", "    // MARK: - Paths")
save = section("    private func write(", "    /// Outcome of reading")
load = section("    private enum LoadOutcome", "    /// Scrub Soniox")
stubs = r"""
import Foundation
import Synchronization

struct Recording: Codable {
    let title: String
    let audioFilename: String
}

struct RecordingIndex {
    let all: [Recording]
    init(_ list: [Recording] = []) { all = list }
}

final class TestDefaults: @unchecked Sendable {
    private let flags = Mutex([String: Bool]())
    func bool(forKey key: String) -> Bool { flags.withLock { $0[key] ?? false } }
    func set(_ value: Bool, forKey key: String) { flags.withLock { $0[key] = value } }
}

final class Store {
    static var documentsDirectory: URL!
    private let defaults: TestDefaults
    private let ioQueue = DispatchQueue(label: "catalog-test")
    private let storeURL: URL
    private struct State {
        var index: RecordingIndex
        var refusesToSave: Bool
        var pendingSave: DispatchWorkItem?
        var lastSaveError: Error?
    }
    private let state: Mutex<State>
    private static func strippingControlTokens(_ value: Recording) -> Recording { value }
"""
helpers = r"""
    static func open(_ at: URL, defaults: TestDefaults = TestDefaults()) -> Store {
        documentsDirectory = at
        return Store(defaults: defaults)
    }
    func awaitBackup() { ioQueue.sync {} }
    var titles: [String] { state.withLock { $0.index.all.map(\.title) } }
    var refuses: Bool { state.withLock { $0.refusesToSave } }
    func saveEmpty() {
        let refuses = self.refuses
        ioQueue.sync { write([], refuses: refuses) }
    }
}

func makeCase(_ name: String) throws -> URL {
    let root = URL(fileURLWithPath: CommandLine.arguments[1]).appendingPathComponent(name)
    try FileManager.default.createDirectory(at: root, withIntermediateDirectories: false)
    return root
}

func file(_ root: URL) -> URL { root.appendingPathComponent("library.json") }
func copies(_ root: URL, prefix: String) throws -> [URL] {
    try FileManager.default.contentsOfDirectory(at: root, includingPropertiesForKeys: nil)
        .filter { $0.lastPathComponent.hasPrefix(prefix) }
}

let fm = FileManager.default
let valid = Data(#"[{"title":"Test","audioFilename":"synthetic.wav"}]"#.utf8)
let invalid = Data("[{".utf8)
let fresh = try makeCase("fresh")
let first = Store.open(fresh)
first.awaitBackup()
precondition(first.titles.isEmpty && !first.refuses)
precondition(!fm.fileExists(atPath: file(fresh).path))
print("PASS: missing catalog starts empty without a recovery file")

let good = try makeCase("valid")
try valid.write(to: file(good))
let defaults = TestDefaults()
let original = Store.open(good, defaults: defaults)
original.awaitBackup()
let backups = try copies(good, prefix: "library.backup-")
let backupBytes = try Data(contentsOf: backups[0])
precondition(original.titles == ["Test"] && backups.count == 1 && backupBytes == valid)
original.saveEmpty()
Store.open(good, defaults: defaults).awaitBackup()
let after = try copies(good, prefix: "library.backup-")
precondition(after == backups)
print("PASS: valid catalog loads and its one-time backup does not rotate on next launch")

let corrupt = try makeCase("corrupt")
try invalid.write(to: file(corrupt))
let separateAudio = corrupt.appendingPathComponent("synthetic.wav")
let audio = Data([1, 2, 3])
try audio.write(to: separateAudio)
let recovered = Store.open(corrupt)
recovered.awaitBackup()
precondition(recovered.titles.isEmpty && !recovered.refuses)
let aside = try copies(corrupt, prefix: "library.corrupt-")
precondition(aside.count == 1)
let asideBytes = try Data(contentsOf: aside[0])
precondition(asideBytes == invalid)
recovered.saveEmpty()
let rawAudio = try Data(contentsOf: separateAudio)
let newData = try Data(contentsOf: file(corrupt))
precondition(rawAudio == audio && newData == Data("[]".utf8))
print("PASS: corrupt catalog preserved; new catalog is empty and separate media bytes remain")
let relaunched = Store.open(corrupt)
relaunched.awaitBackup()
precondition(relaunched.titles.isEmpty)
print("PASS: restart does not reconstruct catalog entries from preserved catalog or media")

let collision = try makeCase("move-fails")
try invalid.write(to: file(collision))
let stamp = Int(Date().timeIntervalSince1970)
for second in (stamp - 1)...(stamp + 60) {
    try Data().write(to: collision.appendingPathComponent("library.corrupt-\(second).json"))
}
let protected = Store.open(collision)
protected.awaitBackup()
precondition(protected.refuses)
protected.saveEmpty()
let protectedBytes = try Data(contentsOf: file(collision))
precondition(protectedBytes == invalid)
print("PASS: if moving aside fails, startup protects the original from subsequent writes")

let unreadable = try makeCase("read-fails")
try valid.write(to: file(unreadable))
try fm.setAttributes([.posixPermissions: 0], ofItemAtPath: file(unreadable).path)
if (try? Data(contentsOf: file(unreadable))) == nil {
    let result = Store.open(unreadable)
    result.awaitBackup()
    precondition(result.titles.isEmpty && !result.refuses)
    try fm.setAttributes([.posixPermissions: 0o600], ofItemAtPath: file(unreadable).path)
    result.saveEmpty()
    let replaced = try Data(contentsOf: file(unreadable))
    precondition(replaced == Data("[]".utf8))
    print("PASS: read error takes the missing branch; a later save can replace the catalog")
} else {
    try fm.setAttributes([.posixPermissions: 0o600], ofItemAtPath: file(unreadable).path)
    print("SKIP: invoking user can read a chmod-000 file")
}
"""
# Inject the test's in-memory preference marker and temporary Documents path.
startup = startup.replace("private init() {", "private init(defaults: TestDefaults) {\n        self.defaults = defaults")
with tempfile.TemporaryDirectory() as work:
    root = Path(work)
    main = root / "main.swift"
    binary = root / "run"
    main.write_text(stubs + startup + save + load + helpers)
    subprocess.run(["swiftc", str(main), "-o", str(binary)], check=True)
    subprocess.run([str(binary), str(root)], check=True)
