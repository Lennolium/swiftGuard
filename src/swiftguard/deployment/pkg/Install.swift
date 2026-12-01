import Foundation
import CryptoKit
import Darwin
import SystemConfiguration

// Replaced by the builder before compilation; neither value comes from root's environment.
let approvedDigest = "@MANIFEST_SHA256@"
let payload = "@PAYLOAD_PATH@"
let base = "/Library/Application Support/dev.lennolium.swiftguard"
let label = "dev.lennolium.swiftguardhelper"
let app = base + "/swiftGuard.app"
let helper = "/Library/PrivilegedHelperTools/swiftGuardhelper"
let legacyHelper = "/Library/PrivilegedHelperTools/" + label
let daemon = "/Library/LaunchDaemons/" + label + ".plist"
let state = base + "/helper-state"
let runtime = base + "/helper-run"
let fm = FileManager.default
struct Failure: Error, CustomStringConvertible {
    let description: String
    init(_ message: String) { description = message }
}
func require(_ condition: Bool, _ message: String) throws {
    if !condition { throw Failure(message) }
}
func exists(_ path: String) -> Bool {
    var st = stat()
    return lstat(path, &st) == 0 || errno != ENOENT
}
func noWriteACL(_ fd: Int32) throws {
    guard let acl = acl_get_fd_np(fd, ACL_TYPE_EXTENDED) else {
        try require(errno == ENOENT, "Cannot verify extended ACL")
        return
    }
    defer { acl_free(UnsafeMutableRawPointer(acl)) }
    var entry: acl_entry_t?
    var index = ACL_FIRST_ENTRY
    while true {
        let result = acl_get_entry(acl, Int32(index.rawValue), &entry)
        if result != 0 {
            try require(errno == EINVAL, "Cannot enumerate ACL")
            break
        }
        index = ACL_NEXT_ENTRY
        var tag = ACL_UNDEFINED_TAG
        var permissions: acl_permset_t?
        try require(acl_get_tag_type(entry!, &tag) == 0 &&
                    acl_get_permset(entry!, &permissions) == 0, "Cannot inspect ACL")
        if tag == ACL_EXTENDED_ALLOW {
            for bit: UInt32 in [2, 4, 5, 6, 8, 10, 12, 13] {
                try require(acl_get_perm_np(permissions!, acl_perm_t(1 << bit)) == 0,
                            "Write-permitting or unverifiable ACL")
            }
        }
    }
}
@discardableResult
func trusted(_ fd: Int32, directory: Bool? = nil, privateMode: Bool = false,
             owner: uid_t = 0) throws -> stat {
    var st = stat()
    try require(fstat(fd, &st) == 0, "Cannot inspect protected entry")
    let kind = st.st_mode & S_IFMT
    try require(st.st_uid == owner && st.st_mode & 0o022 == 0, "Deployment path has unsafe owner or mode")
    try require(kind == S_IFDIR || (kind == S_IFREG && st.st_nlink == 1), "Unsafe deployment entry")
    if let directory {
        try require(kind == (directory ? S_IFDIR : S_IFREG), "Unexpected entry type")
    }
    if privateMode { try require(st.st_mode & 0o077 == 0, "Private state permissions required") }
    try noWriteACL(fd)
    return st
}
func openProtected(_ path: String, directory: Bool = false, privateMode: Bool = false) throws -> Int32 {
    let parts = path.split(separator: "/", omittingEmptySubsequences: false)
    try require(parts.first == "" && parts.dropFirst().allSatisfy {
        !$0.isEmpty && $0 != "." && $0 != ".."
    }, "Noncanonical protected path")
    var fd = open("/", O_RDONLY | O_DIRECTORY | O_NOFOLLOW)
    try require(fd >= 0, "Cannot open filesystem root")
    do {
        try trusted(fd, directory: true)
        for (index, part) in parts.dropFirst().enumerated() {
            let isDirectory = index < parts.count - 2 || directory
            let child = openat(fd, String(part), O_RDONLY | O_NOFOLLOW | O_NONBLOCK |
                               (isDirectory ? O_DIRECTORY : 0))
            try require(child >= 0, "Cannot open protected path: " + path)
            close(fd)
            fd = child
            try trusted(fd, directory: isDirectory,
                        privateMode: privateMode && index == parts.count - 2)
        }
        return fd
    } catch { close(fd); throw error }
}
func check(_ path: String, directory: Bool = false, privateMode: Bool = false) throws {
    let fd = try openProtected(path, directory: directory, privateMode: privateMode)
    close(fd)
}
func syncDirectory(_ path: String) throws {
    let fd = try openProtected(path, directory: true)
    defer { close(fd) }
    try require(fsync(fd) == 0, "Directory durability failed")
    try require(fcntl(fd, F_FULLFSYNC) == 0, "Directory full sync failed")
}
func makeDirectory(_ path: String, mode: mode_t) throws {
    if !exists(path) {
        try require(mkdir(path, mode) == 0, "Cannot create protected directory")
    }
    try check(path, directory: true, privateMode: mode == 0o700)
}
func readProtected(_ path: String, maximum: Int) throws -> Data {
    let fd = try openProtected(path)
    defer { close(fd) }
    var data = Data()
    var buffer = [UInt8](repeating: 0, count: min(maximum + 1, 1 << 20))
    while true {
        let count = read(fd, &buffer, buffer.count)
        try require(count >= 0, "Protected read failed")
        if count == 0 { return data }
        data.append(contentsOf: buffer.prefix(count))
        try require(data.count <= maximum, "Protected input exceeds limit")
    }
}
func digest(_ path: String) throws -> String {
    let fd = try openProtected(path)
    defer { close(fd) }
    var hash = SHA256()
    var buffer = [UInt8](repeating: 0, count: 1 << 20)
    while true {
        let count = read(fd, &buffer, buffer.count)
        try require(count >= 0, "Digest read failed")
        if count == 0 { break }
        hash.update(data: Data(buffer.prefix(count)))
    }
    return hash.finalize().map { String(format: "%02x", $0) }.joined()
}
func writeNew(_ path: String, _ data: Data, mode: mode_t) throws {
    let fd = open(path, O_WRONLY | O_CREAT | O_EXCL | O_NOFOLLOW, mode)
    try require(fd >= 0, "Cannot exclusively create protected file")
    defer { close(fd) }
    try trusted(fd, directory: false)
    try data.withUnsafeBytes { bytes in
        var offset = 0
        while offset < bytes.count {
            let count = write(fd, bytes.baseAddress!.advanced(by: offset), bytes.count - offset)
            try require(count > 0, "Protected write failed")
            offset += count
        }
    }
    try require(fsync(fd) == 0 && fcntl(fd, F_FULLFSYNC) == 0, "File durability failed")
}
func json(_ object: [String: Any]) throws -> Data {
    try JSONSerialization.data(withJSONObject: object, options: [.sortedKeys])
}
func object(_ data: Data) throws -> [String: Any] {
    guard let result = try JSONSerialization.jsonObject(with: data) as? [String: Any] else {
        throw Failure("JSON object required")
    }
    return result
}
func integer(_ value: Any?, equals expected: UInt32) -> Bool {
    guard let value = value as? NSNumber, CFGetTypeID(value) != CFBooleanGetTypeID() else { return false }
    return String(cString: value.objCType) != "d" && value.uint64Value == UInt64(expected)
}
func lowerHex(_ value: Any?, count: Int) -> Bool {
    guard let value = value as? String else { return false }
    return value.utf8.count == count && value.utf8.allSatisfy {
        (48...57).contains($0) || (97...102).contains($0)
    }
}
func manifest(_ data: Data) throws -> [String: Any] {
    try require(data.count <= 4096, "Manifest exceeds limit")
    try uniqueJSONKeys(data)
    let result = try object(data)
    try require(Set(result.keys) == Set(["version", "app_profile", "app_bundle", "app_cdhash",
                                        "helper_binary", "helper_cdhash", "helper_sha256"]),
                "Unexpected manifest fields")
    try require(integer(result["version"], equals: 1) &&
                result["app_profile"] as? String == "certificate_pinned_v1" &&
                result["app_bundle"] as? String == "swiftGuard.app" &&
                result["helper_binary"] as? String == "swiftguardhelper" &&
                lowerHex(result["app_cdhash"], count: 40) &&
                lowerHex(result["helper_cdhash"], count: 40) &&
                lowerHex(result["helper_sha256"], count: 64), "Invalid manifest")
    return result
}
@discardableResult
func run(_ executable: String, _ arguments: [String], checked: Bool = true) throws -> Int32 {
    let process = Process()
    process.executableURL = URL(fileURLWithPath: executable)
    process.arguments = arguments
    process.environment = ["PATH": "/usr/bin:/bin:/usr/sbin:/sbin"]
    process.currentDirectoryURL = URL(fileURLWithPath: "/")
    process.standardInput = FileHandle.nullDevice
    try process.run()
    let deadline = Date().addingTimeInterval(180)
    while process.isRunning && Date() < deadline { usleep(100_000) }
    if process.isRunning {
        kill(process.processIdentifier, SIGKILL)
        process.waitUntilExit()
        throw Failure("Native validation timed out")
    }
    process.waitUntilExit()
    if checked { try require(process.terminationStatus == 0, "Native command failed: " + executable) }
    return process.terminationStatus
}
func verifyTree(_ path: String, entries: inout Int, bytes: inout Int64,
                depth: Int = 0, durable: Bool = false) throws {
    try require(depth <= 64 && entries > 0, "Artifact depth or entry budget exceeded")
    entries -= 1
    var st = stat()
    try require(lstat(path, &st) == 0, "Cannot inspect artifact")
    let directory = st.st_mode & S_IFMT == S_IFDIR
    try check(path, directory: directory)
    if directory {
        for name in try fm.contentsOfDirectory(atPath: path) {
            try verifyTree(path + "/" + name, entries: &entries, bytes: &bytes,
                           depth: depth + 1, durable: durable)
        }
    } else {
        bytes -= st.st_size
        try require(bytes >= 0, "Artifact byte budget exceeded")
    }
    if durable {
        let fd = try openProtected(path, directory: directory)
        defer { close(fd) }
        try require(fsync(fd) == 0 && fcntl(fd, F_FULLFSYNC) == 0, "Artifact durability failed")
    }
}
func move(_ source: String, _ destination: String) throws {
    try require(rename(source, destination) == 0, "Atomic artifact publication failed")
}
func validateRuntime(_ fd: Int32, owner: uid_t = 0) throws {
    try trusted(fd, directory: true, owner: owner)
    let lock = openat(fd, "service.lock", O_RDONLY | O_NOFOLLOW | O_NONBLOCK)
    if lock < 0 {
        try require(errno == ENOENT, "Cannot inspect service lock")
        return
    }
    defer { close(lock) }
    try trusted(lock, directory: false, privateMode: true, owner: owner)
}
func removeContents(_ fd: Int32, owner: uid_t = 0,
                    budget: inout Int, depth: Int = 0) throws {
    try require(depth <= 64 && budget > 0, "Cleanup traversal budget exceeded")
    try trusted(fd, directory: true, owner: owner)
    let duplicate = dup(fd)
    try require(duplicate >= 0, "Cannot duplicate cleanup directory")
    guard let stream = fdopendir(duplicate) else {
        close(duplicate)
        throw Failure("Cannot enumerate cleanup directory")
    }
    defer { closedir(stream) }
    while true {
        errno = 0
        guard let entry = readdir(stream) else {
            try require(errno == 0, "Cleanup enumeration failed")
            break
        }
        let name = withUnsafePointer(to: &entry.pointee.d_name) {
            $0.withMemoryRebound(to: CChar.self, capacity: Int(MAXNAMLEN) + 1) {
                String(cString: $0)
            }
        }
        if name == "." || name == ".." { continue }
        budget -= 1
        try require(budget > 0, "Cleanup entry budget exceeded")
        let child = openat(fd, name, O_RDONLY | O_NOFOLLOW | O_NONBLOCK)
        try require(child >= 0, "Cleanup refuses linked or inaccessible entry")
        do {
            let metadata = try trusted(child, owner: owner)
            let directory = metadata.st_mode & S_IFMT == S_IFDIR
            if directory {
                try removeContents(child, owner: owner, budget: &budget, depth: depth + 1)
            }
            // Protected ancestors and open directory descriptors prevent path substitution.
            try require(unlinkat(fd, name, directory ? AT_REMOVEDIR : 0) == 0,
                        "Cannot remove exact installation stage entry")
            close(child)
        } catch { close(child); throw error }
    }
}
func removeStage(_ path: String) throws {
    let parent = (path as NSString).deletingLastPathComponent
    let name = (path as NSString).lastPathComponent
    try require((parent == base && name.hasPrefix(".swiftguard-stage-")) ||
                (parent == "/Library/PrivilegedHelperTools" && name.hasPrefix(".swiftguard-stage-")) ||
                (parent == "/Library/LaunchDaemons" && name.hasPrefix(".swiftguard-stage-")) ||
                (parent == base + "/package-staging" && path == payload),
                "Cleanup path is not an exact installation stage")
    let parentFD = try openProtected(parent, directory: true)
    defer { close(parentFD) }
    let fd = openat(parentFD, name, O_RDONLY | O_NOFOLLOW | O_DIRECTORY)
    try require(fd >= 0, "Cannot open exact cleanup stage")
    defer { close(fd) }
    try trusted(fd, directory: true, privateMode: true)
    var budget = 100_000
    try removeContents(fd, budget: &budget)
    try require(unlinkat(parentFD, name, AT_REMOVEDIR) == 0, "Cannot remove empty installation stage")
    try syncDirectory(parent)
}
func consoleUID() throws -> UInt32 {
    var uid: uid_t = 0
    var gid: gid_t = 0
    guard let name = SCDynamicStoreCopyConsoleUser(nil, &uid, &gid) as String?,
          uid >= 501, !name.hasPrefix("_"), name != "root", name != "loginwindow",
          let entry = getpwuid(uid),
          entry.pointee.pw_uid == uid, entry.pointee.pw_gid == gid,
          String(cString: entry.pointee.pw_name) == name else {
        throw Failure("An eligible logged-in console user is required; log in and retry")
    }
    return uid
}
func validateEnrollment(_ uid: UInt32) throws -> [String: String] {
    var snapshot: [String: String] = [:]
    guard exists(state) else { return snapshot }
    try check(state, directory: true, privateMode: true)
    for name in try fm.contentsOfDirectory(atPath: state) {
        try require(!name.hasPrefix("enrollment-pending-") && !name.hasPrefix("request-key-pending-"),
                    "Interrupted enrollment requires explicit administrator recovery")
        guard name.hasPrefix("enrollment-permit-") || name.hasPrefix("request-key-") else { continue }
        let path = state + "/" + name
        try check(path, privateMode: true)
        let data = try readProtected(path, maximum: 512)
        let record = try object(data)
        let permit = name.hasPrefix("enrollment-permit-")
        guard let recordedUID = record["uid"] as? NSNumber else { throw Failure("Invalid enrollment UID") }
        let recordUID = recordedUID.uint32Value
        try require(recordUID >= 501 && integer(record["uid"], equals: recordUID) &&
                    integer(record["version"], equals: 1), "Invalid enrollment version or UID")
        try require(name == (permit ? "enrollment-permit-" : "request-key-") + "\(recordUID).json",
                    "Enrollment filename mismatch")
        try require(Set(record.keys) == Set(permit ? ["version", "uid"] : ["version", "uid", "public_key"]),
                    "Unexpected enrollment fields")
        if !permit {
            guard let publicKey = record["public_key"] as? String,
                  lowerHex(publicKey, count: 130), publicKey.hasPrefix("04") else {
                throw Failure("Invalid enrollment key")
            }
        }
        // Enforce unique fields by counting decoded JSON keys, including escaped spellings.
        try uniqueJSONKeys(data)
        let opposite = state + "/" + (permit ? "request-key-" : "enrollment-permit-") + "\(recordUID).json"
        try require(!exists(opposite), "Conflicting enrollment key and permit")
        let fd = try openProtected(path)
        let st = try trusted(fd, privateMode: true)
        close(fd)
        snapshot[name] = "\(st.st_dev):\(st.st_ino):" + (try digest(path))
    }
    return snapshot
}
func uniqueJSONKeys(_ data: Data) throws {
    // Enrollment records are flat objects. Tokenize JSON strings, not colon characters inside strings.
    let text = Array(data)
    var keys = Set<String>()
    var index = 0
    while index < text.count {
        if text[index] != 34 { index += 1; continue }
        let start = index
        index += 1
        while index < text.count {
            if text[index] == 92 { index += 2; continue }
            if text[index] == 34 { break }
            index += 1
        }
        try require(index < text.count, "Invalid JSON string")
        let end = index
        index += 1
        var next = index
        while next < text.count && [9, 10, 13, 32].contains(text[next]) { next += 1 }
        if next < text.count && text[next] == 58 {
            let encoded = Data([91] + text[start...end] + [93])
            guard let values = try JSONSerialization.jsonObject(with: encoded) as? [String],
                  values.count == 1, let key = values.first else {
                throw Failure("Invalid JSON field")
            }
            try require(keys.insert(key).inserted, "Duplicate JSON field")
        }
    }
}
func journalSnapshot() throws -> String? {
    if exists(state) { try check(state, directory: true, privateMode: true) }
    let path = state + "/requests.journal"
    if !exists(path) { return nil }
    let fd = try openProtected(path, privateMode: true)
    defer { close(fd) }
    let st = try trusted(fd, privateMode: true)
    return "\(st.st_dev):\(st.st_ino):\(st.st_size):" + (try digest(path))
}
func preflight() throws {
    try require(geteuid() == 0, "Administrator authorization required")
    umask(0o022)
    try check("/Library", directory: true)
    try makeDirectory("/Library/PrivilegedHelperTools", mode: 0o755)
    try makeDirectory("/Library/LaunchDaemons", mode: 0o755)
    for parent in ["/Library/Application Support", "/Library/PrivilegedHelperTools", "/Library/LaunchDaemons"] {
        try check(parent, directory: true)
    }
    try makeDirectory(base, mode: 0o755)
    try makeDirectory(base + "/package-staging", mode: 0o700)
    try require(!exists(payload), "Package stage already exists; use a newly built package after recovery")
    try checkApplicationsLink()
}
func checkApplicationsLink() throws {
    // Existing app contents are untrusted and must never be executed or followed.
    var st = stat()
    try require(lstat("/Applications", &st) == 0 && st.st_mode & S_IFMT == S_IFDIR &&
                st.st_uid == 0 && st.st_mode & 0o002 == 0, "Unsafe Applications directory")
    let link = "/Applications/swiftGuard.app"
    if exists(link) {
        try require(lstat(link, &st) == 0, "Cannot inspect Applications entry")
        if st.st_mode & S_IFMT == S_IFDIR { return }
        try require(st.st_mode & S_IFMT == S_IFLNK &&
                    (try fm.destinationOfSymbolicLink(atPath: link)) == app,
                    "Applications/swiftGuard.app must be an app directory or the installed link")
    }
}
func replaceApplicationsEntry(_ parentFD: Int32, _ stageFD: Int32,
                              destination: String, owner: uid_t = 0) throws {
    try trusted(stageFD, directory: true, privateMode: true, owner: owner)
    var st = stat()
    if fstatat(parentFD, "swiftGuard.app", &st, AT_SYMLINK_NOFOLLOW) == 0 {
        if st.st_mode & S_IFMT == S_IFLNK {
            var buffer = [CChar](repeating: 0, count: Int(PATH_MAX))
            let size = readlinkat(parentFD, "swiftGuard.app", &buffer, buffer.count)
            try require(size > 0 && size < buffer.count &&
                        String(bytes: buffer.prefix(size).map { UInt8(bitPattern: $0) },
                               encoding: .utf8) == destination,
                        "Unexpected Applications link")
            return
        }
        try require(st.st_mode & S_IFMT == S_IFDIR, "Existing app must be a directory")
        try require(renameatx_np(parentFD, "swiftGuard.app", stageFD,
                                "replaced-legacy.app", UInt32(RENAME_EXCL)) == 0,
                    "Cannot stage the replaced app")
        var moved = stat()
        try require(fstatat(stageFD, "replaced-legacy.app", &moved, AT_SYMLINK_NOFOLLOW) == 0 &&
                    moved.st_dev == st.st_dev && moved.st_ino == st.st_ino &&
                    moved.st_mode & S_IFMT == S_IFDIR, "Existing app changed during replacement")
    } else {
        try require(errno == ENOENT, "Cannot inspect Applications entry")
    }
    try require(symlinkat(destination, parentFD, "swiftGuard.app") == 0,
                "Cannot create Applications link")
    try require(fsync(parentFD) == 0 && fsync(stageFD) == 0,
                "Applications replacement durability failed")
}
func removeUntrustedContents(_ fd: Int32, device: dev_t,
                             budget: inout Int, depth: Int = 0) throws {
    try require(depth <= 64 && budget > 0, "Replaced app cleanup budget exceeded")
    let duplicate = dup(fd)
    try require(duplicate >= 0, "Cannot duplicate replaced app directory")
    guard let stream = fdopendir(duplicate) else {
        close(duplicate)
        throw Failure("Cannot enumerate replaced app")
    }
    defer { closedir(stream) }
    while true {
        errno = 0
        guard let entry = readdir(stream) else {
            try require(errno == 0, "Replaced app enumeration failed")
            break
        }
        let name = withUnsafePointer(to: &entry.pointee.d_name) {
            $0.withMemoryRebound(to: CChar.self, capacity: Int(MAXNAMLEN) + 1) {
                String(cString: $0)
            }
        }
        if name == "." || name == ".." { continue }
        budget -= 1
        try require(budget > 0, "Replaced app entry budget exceeded")
        var st = stat()
        try require(fstatat(fd, name, &st, AT_SYMLINK_NOFOLLOW) == 0 &&
                    st.st_dev == device, "Replaced app changed or crosses a filesystem")
        let directory = st.st_mode & S_IFMT == S_IFDIR
        if directory {
            let child = openat(fd, name, O_RDONLY | O_NOFOLLOW | O_DIRECTORY)
            try require(child >= 0, "Cannot open replaced app directory")
            do {
                var opened = stat()
                try require(fstat(child, &opened) == 0 &&
                            opened.st_dev == st.st_dev && opened.st_ino == st.st_ino,
                            "Replaced app directory changed")
                try removeUntrustedContents(child, device: device, budget: &budget, depth: depth + 1)
                close(child)
            } catch { close(child); throw error }
        }
        var current = stat()
        try require(fstatat(fd, name, &current, AT_SYMLINK_NOFOLLOW) == 0 &&
                    current.st_dev == st.st_dev && current.st_ino == st.st_ino,
                    "Replaced app entry changed")
        try require(unlinkat(fd, name, directory ? AT_REMOVEDIR : 0) == 0,
                    "Cannot remove replaced app entry")
    }
}
func removeReplacedApp(_ stageFD: Int32) throws {
    var st = stat()
    if fstatat(stageFD, "replaced-legacy.app", &st, AT_SYMLINK_NOFOLLOW) != 0 {
        try require(errno == ENOENT, "Cannot inspect replaced app")
        return
    }
    let fd = openat(stageFD, "replaced-legacy.app", O_RDONLY | O_DIRECTORY | O_NOFOLLOW)
    try require(fd >= 0, "Cannot open replaced app")
    defer { close(fd) }
    var opened = stat()
    try require(fstat(fd, &opened) == 0 && opened.st_dev == st.st_dev &&
                opened.st_ino == st.st_ino, "Replaced app changed")
    var budget = 100_000
    try removeUntrustedContents(fd, device: st.st_dev, budget: &budget)
    try require(unlinkat(stageFD, "replaced-legacy.app", AT_REMOVEDIR) == 0,
                "Cannot remove replaced app directory")
}
func runningApplicationPIDs(_ executablePaths: Set<String>) throws -> [pid_t] {
    let count = proc_listallpids(nil, 0)
    try require(count > 0 && count < 100_000, "Cannot enumerate running applications")
    var pids = [pid_t](repeating: 0, count: Int(count) + 1024)
    let found = pids.withUnsafeMutableBytes {
        proc_listallpids($0.baseAddress, Int32($0.count))
    }
    try require(found > 0 && found < pids.count, "Process list changed; retry installation")
    return pids.prefix(Int(found)).filter { pid in
        if pid <= 1 || pid == getpid() { return false }
        var buffer = [CChar](repeating: 0, count: 4096)
        let length = proc_pidpath(pid, &buffer, UInt32(buffer.count))
        if length <= 0 { return false }
        let path = String(cString: buffer)
        let resolved = URL(fileURLWithPath: path).resolvingSymlinksInPath().path
        return executablePaths.contains(resolved)
    }
}
func stopRunningApplications(executablePaths: Set<String>) throws {
    let paths = Set(executablePaths.map {
        URL(fileURLWithPath: $0).resolvingSymlinksInPath().path
    })
    let deadline = Date().addingTimeInterval(30)
    var requested: Set<pid_t> = []
    while true {
        let running = try runningApplicationPIDs(paths)
        if running.isEmpty { return }
        for pid in running where !requested.contains(pid) {
            if try !runningApplicationPIDs(paths).contains(pid) { continue }
            // SIGTERM uses the app's cleanup path without UI authorization or Apple Events.
            let result = kill(pid, SIGTERM)
            try require(result == 0 || errno == ESRCH,
                        "Cannot close running swiftGuard; quit it and retry installation")
            requested.insert(pid)
        }
        try require(Date() < deadline,
                    "swiftGuard did not close; deployment aborted before replacement")
        RunLoop.current.run(until: Date().addingTimeInterval(0.1))
    }
}
func requireLegacyApplicationStopped(_ legacy: String) throws {
    var entry = stat()
    if lstat(legacy, &entry) == 0 {
        if entry.st_mode & S_IFMT == S_IFDIR {
            let legacyExecutable = legacy + "/Contents/MacOS/swiftGuard"
            let resolved = URL(fileURLWithPath: legacyExecutable).resolvingSymlinksInPath().path
            try require(try runningApplicationPIDs([resolved]).isEmpty,
                        "Quit the existing Applications/swiftGuard.app and retry installation")
        } else {
            try require(entry.st_mode & S_IFMT == S_IFLNK, "Unexpected Applications entry")
        }
    } else {
        try require(errno == ENOENT, "Cannot inspect existing Applications app")
    }
}
func stopRunningApplications() throws {
    try requireLegacyApplicationStopped("/Applications/swiftGuard.app")
    let executable = app + "/Contents/MacOS/swiftGuard"
    if exists(app) {
        try check(executable)
        try stopRunningApplications(executablePaths: [executable])
    }
}
func install() throws {
    try require(geteuid() == 0, "Administrator authorization required")
    umask(0o022)
    try check(payload, directory: true, privateMode: true)
    let lockPath = base + "/production-install.lock"
    let lock = open(lockPath, O_RDWR | O_CREAT | O_NOFOLLOW | O_NONBLOCK, 0o600)
    try require(lock >= 0, "Cannot open installer lock")
    defer { close(lock) }
    try trusted(lock, directory: false, privateMode: true)
    try require(flock(lock, LOCK_EX | LOCK_NB) == 0, "Another installer is active")
    let uid = try consoleUID()
    try require(try digest(payload + "/production-manifest.json") == approvedDigest,
                "Package manifest is not the compiled approved build")
    let approval = try manifest(readProtected(payload + "/production-manifest.json", maximum: 4096))
    guard let appPin = approval["app_cdhash"] as? String,
          let helperPin = approval["helper_cdhash"] as? String else {
        throw Failure("Invalid manifest identity pins")
    }
    for path in [app, helper, legacyHelper, daemon, base + "/production-trust.json"] where exists(path) {
        try check(path, directory: path == app)
    }
    try checkApplicationsLink()
    var budget = 100_000
    var bytes: Int64 = 8 << 30
    try verifyTree(payload + "/swiftGuard.app", entries: &budget, bytes: &bytes)
    try verifyTree(payload + "/swiftguardhelper", entries: &budget, bytes: &bytes)
    try require(try digest(payload + "/swiftguardhelper") == approval["helper_sha256"] as? String,
                "Helper hash differs from approved build")
    let verifier = payload + "/swiftguardhelper"
    for (artifact, pin, flag) in [(verifier, helperPin, "--verify-production-helper"),
                                  (payload + "/swiftGuard.app", appPin, "--verify-production-install")] {
        try run("/usr/bin/codesign", ["--verify", "--deep", "--strict", "-R", "=cdhash H\"\(pin)\"", artifact])
        // Only the exact hashed, signature-verified helper is allowed to execute as root.
        try run(verifier, [flag, artifact, pin])
    }
    let info = try PropertyListSerialization.propertyList(
        from: readProtected(payload + "/swiftGuard.app/Contents/Info.plist", maximum: 1 << 20),
        format: nil) as? [String: Any]
    try require(info?["CFBundleIdentifier"] as? String == "dev.lennolium.swiftguard" &&
                info?["CFBundleExecutable"] as? String == "swiftGuard", "Unexpected app identity")
    _ = try journalSnapshot()
    _ = try validateEnrollment(uid)
    if exists(runtime) {
        let fd = try openProtected(runtime, directory: true)
        defer { close(fd) }
        try validateRuntime(fd)
    }
    let token = UUID().uuidString.lowercased()
    let appStage = base + "/.swiftguard-stage-" + token
    let helperStage = "/Library/PrivilegedHelperTools/.swiftguard-stage-" + token
    let plistStage = "/Library/LaunchDaemons/.swiftguard-stage-" + token
    for stage in [appStage, helperStage, plistStage] { try makeDirectory(stage, mode: 0o700) }
    // Failed transaction stages are retained; successful transactions remove only their exact stages.
    try fm.copyItem(atPath: payload + "/swiftGuard.app", toPath: appStage + "/swiftGuard.app")
    try fm.copyItem(atPath: verifier, toPath: helperStage + "/swiftguardhelper")
    budget = 100_000; bytes = 8 << 30
    try verifyTree(appStage, entries: &budget, bytes: &bytes, durable: true)
    try verifyTree(helperStage, entries: &budget, bytes: &bytes, durable: true)
    try require(try digest(helperStage + "/swiftguardhelper") == approval["helper_sha256"] as? String,
                "Transferred helper hash mismatch")
    for (artifact, pin, flag) in [(helperStage + "/swiftguardhelper", helperPin, "--verify-production-helper"),
                                  (appStage + "/swiftGuard.app", appPin, "--verify-production-install")] {
        try run("/usr/bin/codesign", ["--verify", "--deep", "--strict", "-R", "=cdhash H\"\(pin)\"", artifact])
        try run(verifier, [flag, artifact, pin])
    }
    try writeNew(appStage + "/production-trust.json", json([
        "version": 2, "app_profile": "certificate_pinned_v1", "app_bundle": app,
        "app_cdhash": appPin, "helper_binary": helper, "service_uid": uid]), mode: 0o644)
    let plist: [String: Any] = [
        "Label": label, "ProgramArguments": [helper, "--serve"], "RunAtLoad": true,
        "AssociatedBundleIdentifiers": ["dev.lennolium.swiftguard"],
        "KeepAlive": false, "ThrottleInterval": 10, "ExitTimeOut": 40,
        "Umask": 63, "ProcessType": "Background"]
    try writeNew(plistStage + "/daemon.plist",
                 PropertyListSerialization.data(fromPropertyList: plist, format: .xml, options: 0), mode: 0o644)
    var serviceLock: Int32 = -1
    defer { if serviceLock >= 0 { close(serviceLock) } }
    var disrupted = false
    do {
        try stopRunningApplications()
        disrupted = true
        if try run("/bin/launchctl", ["print", "system/" + label], checked: false) == 0 {
            try run("/bin/launchctl", ["bootout", "system/" + label])
        }
        if exists(runtime + "/service.lock") {
            serviceLock = try openProtected(runtime + "/service.lock", privateMode: true)
            let deadline = Date().addingTimeInterval(45)
            while flock(serviceLock, LOCK_EX | LOCK_NB) != 0 {
                try require(Date() < deadline, "Service did not stop; deployment aborted")
                usleep(100_000)
            }
        }
        let before = try journalSnapshot()
        let enrollment = try validateEnrollment(uid)
        try makeDirectory(state, mode: 0o700)
        try syncDirectory(base)
        let permit = state + "/enrollment-permit-\(uid).json"
        let key = state + "/request-key-\(uid).json"
        if !exists(permit) && !exists(key) {
            let pending = state + "/enrollment-pending-\(uid).json"
            try writeNew(pending, json(["version": 1, "uid": uid]), mode: 0o600)
            try syncDirectory(state)
            try move(pending, permit)
            try syncDirectory(state)
        }
        try require(try consoleUID() == uid, "Console session changed; retry installation")
        try stopRunningApplications()
        if exists(app) { try move(app, appStage + "/previous.app") }
        try move(appStage + "/swiftGuard.app", app)
        try move(helperStage + "/swiftguardhelper", helper)
        try move(plistStage + "/daemon.plist", daemon)
        // Trust is the final cross-artifact commit, never a speculative rollback.
        try move(appStage + "/production-trust.json", base + "/production-trust.json")
        if exists(legacyHelper) {
            try check(legacyHelper)
            try move(legacyHelper, helperStage + "/previous-helper")
        }
        for parent in [base, "/Library/PrivilegedHelperTools", "/Library/LaunchDaemons"] {
            try syncDirectory(parent)
        }
        try require(try journalSnapshot() == before, "Journal changed unexpectedly")
        let after = try validateEnrollment(uid)
        try require(enrollment.allSatisfy { after[$0.key] == $0.value }, "Existing enrollment changed")
        try checkApplicationsLink()
        let applicationsFD = open("/Applications", O_RDONLY | O_NOFOLLOW | O_DIRECTORY)
        try require(applicationsFD >= 0, "Cannot open Applications")
        let replacementFD = try openProtected(appStage, directory: true, privateMode: true)
        do {
            try replaceApplicationsEntry(applicationsFD, replacementFD, destination: app)
            close(applicationsFD); close(replacementFD)
        } catch { close(applicationsFD); close(replacementFD); throw error }
        if serviceLock >= 0 { close(serviceLock); serviceLock = -1 }
        try run("/bin/launchctl", ["enable", "system/" + label])
        try run("/bin/launchctl", ["bootstrap", "system", daemon])
        try run("/bin/launchctl", ["print", "system/" + label])
    } catch {
        if disrupted {
            var stopConfirmed = false
            do {
                stopConfirmed = try run("/bin/launchctl", ["bootout", "system/" + label],
                                        checked: false) == 0
                if !stopConfirmed {
                    fputs("Recovery bootout was not confirmed; service state is unconfirmed.\n", stderr)
                }
            } catch {
                fputs("Recovery bootout could not complete; service state is unconfirmed.\n", stderr)
            }
            let status = stopConfirmed ? "helper stop confirmed" : "helper state unconfirmed"
            fputs("Installation interrupted: \(status). No rollback is claimed. Preserve package stages and helper-state; an administrator must inspect and reinstall a fresh package.\n", stderr)
        }
        throw error
    }
    do {
        let replacementFD = try openProtected(appStage, directory: true, privateMode: true)
        do {
            try removeReplacedApp(replacementFD)
            close(replacementFD)
        } catch { close(replacementFD); throw error }
        for stage in [appStage, helperStage, plistStage, payload] { try removeStage(stage) }
    } catch {
        fputs("Installed artifacts and launchd registration completed, but exact-stage cleanup failed. Service was not stopped for cleanup. Administrator recovery is required; application handshake has not been tested.\n", stderr)
        throw error
    }
    print("Installed exact locally pinned build; launchd registration verified only. Open swiftGuard in Applications for normal authenticated connection. No app was launched as root.")
}
do {
    let arguments = Array(CommandLine.arguments.dropFirst())
    if arguments == ["--check"] {
        try require(lowerHex(approvedDigest, count: 64) &&
                    payload.hasPrefix(base + "/package-staging/") &&
                    lowerHex(String(payload.dropFirst((base + "/package-staging/").count)), count: 32),
                    "Invalid compiled installation plan")
        print(String(data: try json([
            "manifest_sha256": approvedDigest, "payload": payload, "app": app,
            "helper": helper, "trust_committed_last": true, "runtime_dependencies": "macOS only",
            "enrollment": "console-uid-permit-v1", "keep_alive": false,
            "trust_version": 2, "service_uid_source": "authorized-console-user"
        ]), encoding: .utf8)!)
    } else if arguments.count == 3 && arguments[0] == "--fixture-filesystem" {
        try require(getuid() != 0 && geteuid() != 0, "Fixtures must never run as root")
        let fd = open(arguments[2], O_RDONLY | O_DIRECTORY | O_NOFOLLOW)
        try require(fd >= 0, "Cannot open fixture directory")
        defer { close(fd) }
        switch arguments[1] {
        case "runtime":
            try validateRuntime(fd, owner: getuid())
        case "stage":
            try trusted(fd, directory: true, privateMode: true, owner: getuid())
        case "cleanup":
            try trusted(fd, directory: true, privateMode: true, owner: getuid())
            var budget = 100_000
            try removeContents(fd, owner: getuid(), budget: &budget)
        case "replace-app":
            let stage = openat(fd, "stage", O_RDONLY | O_DIRECTORY | O_NOFOLLOW)
            try require(stage >= 0, "Missing replacement fixture stage")
            defer { close(stage) }
            try replaceApplicationsEntry(fd, stage, destination: "/fixture/swiftGuard.app",
                                         owner: getuid())
            try removeReplacedApp(stage)
        default: throw Failure("Unknown filesystem fixture operation")
        }
        print("Native filesystem fixture completed without installed-path access.")
    } else if arguments.count == 2 && arguments[0] == "--fixture-native" {
        // This mode parses an isolated manifest only. It cannot change any installation path.
        try require(getuid() != 0 && geteuid() != 0, "Fixtures must never run as root")
        let fd = open(arguments[1], O_RDONLY | O_NOFOLLOW | O_NONBLOCK)
        try require(fd >= 0, "Cannot open native fixture")
        defer { close(fd) }
        var metadata = stat()
        try require(fstat(fd, &metadata) == 0 && metadata.st_mode & S_IFMT == S_IFREG &&
                    metadata.st_size <= 4096, "Bounded regular manifest fixture required")
        let data = try FileHandle(fileDescriptor: fd, closeOnDealloc: false).readToEnd() ?? Data()
        _ = try manifest(data)
        print("Native manifest fixture accepted; installation was not attempted.")
    } else if arguments == ["--preflight"] {
        try preflight()
    } else if arguments == ["--install"] {
        try install()
    } else {
        throw Failure("Expected --check, --preflight or --install")
    }
} catch {
    fputs("swiftGuard package installation failed: \(error)\n", stderr)
    exit(1)
}
