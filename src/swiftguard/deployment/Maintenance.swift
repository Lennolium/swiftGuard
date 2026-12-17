import AppKit
import Security

// Compiled with the installer's protected-path and bounded cleanup helpers.
let maintenance = app + "/Contents/Resources/swiftguard-maintenance"
let german = Locale.preferredLanguages.first?.hasPrefix("de") == true
func localized(_ english: String, _ deutsch: String) -> String {
    german ? deutsch : english
}
func authorizationScript(_ arguments: [String]) throws -> NSAppleScript {
    try require(arguments == ["--start"] || arguments == ["--stop"] ||
                arguments == ["--restart"] || arguments == ["--uninstall"] ||
                arguments == ["--uninstall", "--remove-data"], "Invalid arguments")
    let command = "'" + maintenance + "' --authorized " + arguments.joined(separator: " ")
    let literal = command.replacingOccurrences(of: "\\", with: "\\\\")
        .replacingOccurrences(of: "\"", with: "\\\"")
    guard let script = NSAppleScript(source:
        "do shell script \"" + literal + "\" with administrator privileges") else {
        throw Failure("Cannot create administrator authorization request")
    }
    return script
}
func removeExact(_ path: String, owner: uid_t) throws {
    let parent = URL(fileURLWithPath: path).deletingLastPathComponent().path
    let name = URL(fileURLWithPath: path).lastPathComponent
    let parentFD = open(parent, O_RDONLY | O_DIRECTORY | O_NOFOLLOW)
    if parentFD < 0 {
        try require(errno == ENOENT, "Cannot open cleanup parent")
        return
    }
    defer { close(parentFD) }
    var metadata = stat()
    if fstatat(parentFD, name, &metadata, AT_SYMLINK_NOFOLLOW) != 0 {
        try require(errno == ENOENT, "Cannot inspect cleanup target")
        return
    }
    try require(metadata.st_uid == owner, "Unexpected cleanup owner")
    let directory = metadata.st_mode & S_IFMT == S_IFDIR
    if directory {
        let descriptor = openat(parentFD, name, O_RDONLY | O_DIRECTORY | O_NOFOLLOW)
        try require(descriptor >= 0, "Cannot open cleanup directory")
        defer { close(descriptor) }
        var opened = stat()
        try require(fstat(descriptor, &opened) == 0 && opened.st_ino == metadata.st_ino &&
                    opened.st_dev == metadata.st_dev, "Cleanup directory changed")
        var budget = 100_000
        try removeUntrustedContents(descriptor, device: metadata.st_dev, budget: &budget)
    }
    var current = stat()
    try require(fstatat(parentFD, name, &current, AT_SYMLINK_NOFOLLOW) == 0 &&
                current.st_ino == metadata.st_ino && current.st_dev == metadata.st_dev,
                "Cleanup target changed")
    try require(unlinkat(parentFD, name, directory ? AT_REMOVEDIR : 0) == 0,
                "Cannot remove cleanup target")
}
func cleanUser(_ removeData: Bool) throws {
    let uid = getuid()
    try require(uid >= 501 && geteuid() == uid && uid == (try consoleUID()),
                "Cleanup requires the logged-in user")
    guard let entry = getpwuid(uid) else { throw Failure("Unknown user") }
    let home = String(cString: entry.pointee.pw_dir)
    try require(home.hasPrefix("/") && home != "/", "Invalid home")
    // A missing service is normal; all other launchctl failures are surfaced.
    for login in ["dev.lennolium.swiftguard", "dev.lennolium.swiftguard.login"] {
        let status = try run("/bin/launchctl", ["print", "gui/\(uid)/" + login],
                             checked: false, quietStderr: true)
        try require(status == 0 || status == 113,
                    "Cannot determine login service state for \(login) (exit \(status))")
        if status == 0 {
            try run("/bin/launchctl", ["bootout", "gui/\(uid)/" + login])
        }
        try removeExact(home + "/Library/LaunchAgents/" + login + ".plist", owner: uid)
    }
    if !removeData { return }
    try removeUserData(home: home, uid: uid)
}
func deleteClassicPassword(_ service: String, keychains: CFTypeRef? = nil) -> OSStatus {
    let account = "swiftguard@lennolium.dev"
    return service.withCString { serviceBytes in
        account.withCString { accountBytes in
            var removed = false
            for _ in 0..<128 {
                var item: SecKeychainItem?
                let found = SecKeychainFindGenericPassword(
                    keychains, UInt32(service.utf8.count), serviceBytes,
                    UInt32(account.utf8.count), accountBytes, nil, nil, &item)
                if found == errSecItemNotFound {
                    return removed ? errSecSuccess : errSecInvalidOwnerEdit
                }
                guard found == errSecSuccess else { return found }
                guard let item else { return errSecInternalComponent }
                let deleted = SecKeychainItemDelete(item)
                guard deleted == errSecSuccess else { return deleted }
                removed = true
            }
            return errSecInternalComponent
        }
    }
}
func deleteClassicKey(_ query: [CFString: Any]) -> OSStatus {
    var search = query
    search[kSecReturnRef] = true
    search[kSecMatchLimit] = kSecMatchLimitOne
    var removed = false
    for _ in 0..<128 {
        var result: CFTypeRef?
        let found = SecItemCopyMatching(search as CFDictionary, &result)
        if found == errSecItemNotFound {
            return removed ? errSecSuccess : errSecInvalidOwnerEdit
        }
        guard found == errSecSuccess else { return found }
        guard let result, CFGetTypeID(result) == SecKeyGetTypeID() else {
            return errSecInternalComponent
        }
        // On macOS, classic SecKey references are also keychain item references.
        let item = unsafeBitCast(result, to: SecKeychainItem.self)
        let deleted = SecKeychainItemDelete(item)
        guard deleted == errSecSuccess else { return deleted }
        removed = true
    }
    return errSecInternalComponent
}
func clearPreferences(_ domain: CFString) throws {
    let user = kCFPreferencesCurrentUser
    let host = kCFPreferencesAnyHost
    try require(CFPreferencesSynchronize(domain, user, host),
                "Cannot synchronize application preferences")
    if let keys = CFPreferencesCopyKeyList(domain, user, host) {
        CFPreferencesSetMultiple(nil, keys, domain, user, host)
        try require(CFPreferencesSynchronize(domain, user, host),
                    "Cannot remove application preferences")
    }
}
func removeUserData(home: String, uid: uid_t) throws {
    for service in ["swiftGuard-hash", "swiftGuard-key"] {
        var status = SecItemDelete([
            kSecClass: kSecClassGenericPassword,
            kSecAttrService: service,
            kSecAttrAccount: "swiftguard@lennolium.dev"
        ] as CFDictionary)
        if status == errSecInvalidOwnerEdit {
            status = deleteClassicPassword(service)
        }
        try require(status == errSecSuccess || status == errSecItemNotFound,
                    "Cannot remove configuration Keychain item \(service) (\(status))")
    }
    let keyQuery: [CFString: Any] = [
        kSecClass: kSecClassKey,
        kSecAttrApplicationTag: Data(
            "dev.lennolium.swiftguard.helper-signing.v1.\(uid)".utf8),
        kSecAttrKeyClass: kSecAttrKeyClassPrivate,
        kSecAttrKeyType: kSecAttrKeyTypeECSECPrimeRandom
    ]
    var status = SecItemDelete(keyQuery as CFDictionary)
    if status == errSecInvalidOwnerEdit {
        status = deleteClassicKey(keyQuery)
    }
    try require(status == errSecSuccess || status == errSecItemNotFound,
                "Cannot remove helper signing key (\(status))")
    try clearPreferences("dev.lennolium.swiftguard" as CFString)
    try removeUserDataFiles(home: home, uid: uid)
}
func removeUserDataFiles(home: String, uid: uid_t) throws {
    for folder in ["Application Support", "Logs", "Caches"] {
        try removeExact(home + "/Library/" + folder + "/dev.lennolium.swiftguard",
                        owner: uid)
    }
    try removeExact(home + "/Library/Preferences/dev.lennolium.swiftguard.plist",
                    owner: uid)
}
func validateMaintenanceIdentity() throws -> UInt32 {
    let uid = try consoleUID()
    let trust = try object(readProtected(base + "/production-trust.json", maximum: 4096))
    try require(integer(trust["version"], equals: 2) &&
                integer(trust["service_uid"], equals: uid) &&
                trust["app_bundle"] as? String == app &&
                trust["helper_binary"] as? String == helper &&
                lowerHex(trust["app_cdhash"], count: 40),
                "Installed trust does not authorize this console user")
    guard let appPin = trust["app_cdhash"] as? String else {
        throw Failure("Invalid installed app identity")
    }
    let descriptor = try openProtected(maintenance)
    close(descriptor)
    try run("/usr/bin/codesign", ["--verify", "--deep", "--strict", "-R",
        "=cdhash H\"\(appPin)\"", app])
    return uid
}
func waitForMaintenanceService(_ serviceLock: inout Int32) throws {
    if exists(runtime + "/service.lock") {
        serviceLock = try openProtected(runtime + "/service.lock", privateMode: true)
        let deadline = Date().addingTimeInterval(45)
        while flock(serviceLock, LOCK_EX | LOCK_NB) != 0 {
            try require(Date() < deadline, "Helper did not stop; maintenance aborted")
            usleep(100_000)
        }
    }
}
func uninstallArtifacts(uid: UInt32, removeData: Bool) throws {
    try run("/bin/launchctl", ["asuser", "\(uid)", "/usr/bin/sudo", "-n",
        "-u", "#\(uid)", maintenance, removeData ? "--clean-user-data" : "--clean-user"])
    let applications = "/Applications/swiftGuard.app"
    if exists(applications) {
        try require(try fileManager.destinationOfSymbolicLink(atPath: applications) == app,
                    "Applications entry is no longer the installed link")
        try require(unlink(applications) == 0, "Cannot remove Applications link")
    }
    for path in [daemon, helper, base + "/production-trust.json", state, runtime] {
        try removeExact(path, owner: 0)
    }
    // App removal is last; the independent native process reports failures.
    try removeExact(app, owner: 0)
    let staging = base + "/package-staging"
    if exists(staging) {
        try check(staging, directory: true, privateMode: true)
        try require(rmdir(staging) == 0,
                    "Old package stages remain; administrator cleanup is required")
    }
    try removeExact(base + "/production-install.lock", owner: 0)
    try require(rmdir(base) == 0,
                "Unrecognized deployment files remain; administrator cleanup is required")
}
func requireMaintenanceOperation(_ operation: String) throws {
    try require(operation == "--start" || operation == "--stop" ||
                operation == "--restart" || operation == "--uninstall",
                "Unknown maintenance operation")
}
func applyStoppedMaintenance(_ operation: String, serviceLock: inout Int32,
                             uid: UInt32, removeData: Bool) throws {
    if operation == "--stop" {
        let stopped = try run("/bin/launchctl", ["print", "system/" + label], checked: false)
        try require(stopped == 113, "Helper stop could not be verified")
        return
    }
    if operation == "--start" || operation == "--restart" {
        if serviceLock >= 0 { close(serviceLock); serviceLock = -1 }
        try run("/bin/launchctl", ["enable", "system/" + label])
        try run("/bin/launchctl", ["bootstrap", "system", daemon])
        try run("/bin/launchctl", ["print", "system/" + label])
        return
    }
    try uninstallArtifacts(uid: uid, removeData: removeData)
}
func maintain(_ operation: String, removeData: Bool) throws {
    try require(geteuid() == 0, "Administrator authorization required")
    try requireMaintenanceOperation(operation)
    let uid = try validateMaintenanceIdentity()
    let lock = try openProtected(base + "/production-install.lock", privateMode: true)
    defer { close(lock) }
    try require(flock(lock, LOCK_EX | LOCK_NB) == 0, "Another installation or maintenance is active")
    if operation == "--uninstall" { try stopRunningApplications() }
    try check(daemon)
    try check(helper)
    let status = try run("/bin/launchctl", ["print", "system/" + label], checked: false)
    try require(status == 0 || status == 113, "Cannot determine helper service state")
    let loaded = status == 0
    if operation == "--start" && loaded {
        try run("/bin/launchctl", ["kickstart", "system/" + label])
        return
    }
    if loaded {
        try run("/bin/launchctl", ["bootout", "system/" + label])
    }
    var serviceLock: Int32 = -1
    defer { if serviceLock >= 0 { close(serviceLock) } }
    try waitForMaintenanceService(&serviceLock)
    try require(try consoleUID() == uid, "Console user changed; maintenance aborted")
    try applyStoppedMaintenance(operation, serviceLock: &serviceLock, uid: uid, removeData: removeData)
}
func showResult(_ message: String, failed: Bool) {
    NSApplication.shared.setActivationPolicy(.accessory)
    NSApplication.shared.activate(ignoringOtherApps: true)
    let alert = NSAlert()
    alert.alertStyle = failed ? .critical : .informational
    alert.messageText = failed
        ? localized("swiftGuard maintenance failed", "swiftGuard-Wartung fehlgeschlagen")
        : localized("swiftGuard uninstalled", "swiftGuard deinstalliert")
    alert.informativeText = message
    alert.runModal()
}
do {
    let arguments = Array(CommandLine.arguments.dropFirst())
    if arguments == ["--check"] {
        var error: NSDictionary?
        for operation in ["--start", "--stop", "--restart", "--uninstall"] {
            try require(try authorizationScript([operation]).compileAndReturnError(&error),
                        "Administrator authorization script does not compile")
        }
        print("swiftGuard maintenance: start, stop, restart, uninstall; fixed paths; administrator approval")
    } else if arguments.count == 2 && arguments[0] == "--fixture-remove" {
        try require(getuid() != 0 && geteuid() == getuid(),
                    "Fixtures must never run as root")
        try require(arguments[1].hasPrefix(NSTemporaryDirectory()) &&
                    URL(fileURLWithPath: arguments[1]).lastPathComponent == "target",
                    "Only an isolated temporary target fixture is accepted")
        try removeExact(arguments[1], owner: getuid())
    } else if arguments == ["--clean-user"] || arguments == ["--clean-user-data"] {
        try cleanUser(arguments == ["--clean-user-data"])
    } else if arguments.count == 2 && arguments[0] == "--authorized" {
        try maintain(arguments[1], removeData: false)
    } else if arguments == ["--authorized", "--uninstall", "--remove-data"] {
        try maintain("--uninstall", removeData: true)
    } else {
        try require(getuid() >= 501 && geteuid() == getuid(),
                    "Launch maintenance as the logged-in user")
        try require(arguments == ["--start"] || arguments == ["--stop"] ||
                    arguments == ["--restart"] || arguments == ["--uninstall"] ||
                    arguments == ["--uninstall", "--remove-data"], "Invalid arguments")
        try require(CommandLine.arguments[0] == maintenance, "Use the installed maintenance tool")
        var error: NSDictionary?
        let appleScript = try authorizationScript(arguments)
        let result = appleScript.executeAndReturnError(&error)
        if let error {
            let code = error[NSAppleScript.errorNumber] as? Int
            if code == -128 { exit(2) }
            throw Failure(error[NSAppleScript.errorMessage] as? String ??
                          "Administrator operation failed")
        }
        _ = result
        if arguments.first == "--uninstall" {
            showResult(localized(
                "The app, privileged helper and login startup were removed. Personal data was " +
                (arguments.contains("--remove-data") ? "removed for this user." : "kept."),
                "App, privilegierter Helper und Autostart wurden entfernt. Persönliche Daten wurden " +
                (arguments.contains("--remove-data") ? "für diesen Benutzer gelöscht." : "behalten.")),
                failed: false)
        }
    }
} catch {
    fputs("swiftGuard maintenance failed: \(error)\n", stderr)
    if geteuid() != 0 {
        showResult(localized(
            "Maintenance did not complete. Protection or the helper may be stopped. " +
            "Reinstall the PKG to recover.\n\n",
            "Die Wartung wurde nicht abgeschlossen. Schutz oder Helper können beendet sein. " +
            "Installiere die PKG zur Wiederherstellung erneut.\n\n") + "\(error)", failed: true)
    }
    exit(1)
}
