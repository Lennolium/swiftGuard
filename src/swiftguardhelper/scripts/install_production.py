#!/usr/bin/python3
"""Explicit, fail-closed deployment of one administrator-approved local build."""

import ctypes
import errno
import fcntl
import hashlib
import json
import os
from pathlib import Path
import plistlib
import pwd
import re
import shutil
import stat
import subprocess
import sys
import time
import uuid

LABEL = "dev.lennolium.swiftguardhelper"
BASE = Path("/Library/Application Support/dev.lennolium.swiftguard")
APP = BASE / "swiftGuard.app"
HELPER = Path("/Library/PrivilegedHelperTools/swiftGuardhelper")
LEGACY_HELPER = HELPER.parent / LABEL
PLIST = Path("/Library/LaunchDaemons") / (LABEL + ".plist")
TRUST = BASE / "production-trust.json"
STATE = BASE / "helper-state"
RUNTIME = BASE / "helper-run"
ENV = {"PATH": "/usr/bin:/bin:/usr/sbin:/sbin"}
MAX_ENTRIES = 100_000
MAX_BYTES = 8 << 30


def fail(message):
    raise ValueError(message)


def strict_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            fail("Duplicate JSON field")
        result[key] = value
    return result


def decode_manifest(data):
    if len(data) > 4096:
        fail("Manifest too large")
    manifest = json.loads(data, object_pairs_hook=strict_object)
    if not isinstance(manifest, dict) or set(manifest) != {
        "version", "app_profile", "app_bundle", "app_cdhash",
        "helper_binary", "helper_cdhash", "helper_sha256",
    }:
        fail("Unexpected manifest fields")
    if type(manifest["version"]) is not int or manifest["version"] != 1:
        fail("Unsupported manifest version")
    if manifest["app_profile"] != "certificate_pinned_v1":
        fail("Unsupported app identity profile")
    if manifest["app_bundle"] != "swiftGuard.app" or manifest["helper_binary"] != "swiftguardhelper":
        fail("Unexpected artifact names")
    for field, length in (("app_cdhash", 40), ("helper_cdhash", 40), ("helper_sha256", 64)):
        if not isinstance(manifest[field], str) or not re.fullmatch(
            "[0-9a-f]{" + str(length) + "}", manifest[field]
        ):
            fail("Invalid identity digest")
    return manifest


def no_write_acl(fd):
    """Match the helper's fail-closed macOS extended write-ACL policy."""
    lib = ctypes.CDLL("/usr/lib/libSystem.B.dylib", use_errno=True)
    pointer = ctypes.c_void_p
    lib.acl_get_fd_np.argtypes = [ctypes.c_int, ctypes.c_uint]
    lib.acl_get_fd_np.restype = pointer
    lib.acl_get_entry.argtypes = [pointer, ctypes.c_int, ctypes.POINTER(pointer)]
    lib.acl_get_tag_type.argtypes = [pointer, ctypes.POINTER(ctypes.c_uint)]
    lib.acl_get_permset.argtypes = [pointer, ctypes.POINTER(pointer)]
    lib.acl_get_perm_np.argtypes = [pointer, ctypes.c_uint]
    lib.acl_free.argtypes = [pointer]
    acl = lib.acl_get_fd_np(fd, 0x100)
    if not acl:
        if ctypes.get_errno() == errno.ENOENT:
            return
        fail("Cannot verify extended ACL")
    try:
        index = 0
        while True:
            entry = pointer()
            if lib.acl_get_entry(acl, index, ctypes.byref(entry)) != 0:
                if ctypes.get_errno() == errno.EINVAL:
                    break
                fail("Cannot read extended ACL")
            index = -1
            tag = ctypes.c_uint()
            permissions = pointer()
            if lib.acl_get_tag_type(entry, ctypes.byref(tag)) != 0 or lib.acl_get_permset(
                entry, ctypes.byref(permissions)
            ) != 0:
                fail("Cannot read ACL permissions")
            if tag.value == 1:
                for bit in (2, 4, 5, 6, 8, 10, 12, 13):
                    if lib.acl_get_perm_np(permissions, 1 << bit) != 0:
                        fail("Write-permitting or unverifiable ACL")
    finally:
        lib.acl_free(acl)


def trusted_fd(fd):
    metadata = os.fstat(fd)
    if metadata.st_uid != 0 or metadata.st_mode & 0o022:
        fail("Non-root-owned or writable deployment path")
    if not stat.S_ISDIR(metadata.st_mode) and not (
        stat.S_ISREG(metadata.st_mode) and metadata.st_nlink == 1
    ):
        fail("Unsafe deployment entry")
    no_write_acl(fd)
    return metadata


def open_path(path, protected=False, directory=False):
    """No-follow every component, including artifact-source ancestors."""
    path = os.fspath(path)
    if not path.startswith("/") or any(part in ("", ".", "..") for part in path.split("/")[1:]):
        fail("Noncanonical absolute path")
    fd = os.open("/", os.O_RDONLY | os.O_DIRECTORY)
    try:
        if protected:
            trusted_fd(fd)
        parts = path.split("/")[1:]
        for index, name in enumerate(parts):
            flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
            if index < len(parts) - 1 or directory:
                flags |= os.O_DIRECTORY
            child = os.open(name, flags, dir_fd=fd)
            os.close(fd)
            fd = child
            if protected:
                trusted_fd(fd)
        return fd
    except BaseException:
        os.close(fd)
        raise


def check_path(path, directory=False):
    fd = open_path(path, protected=True, directory=directory)
    os.close(fd)


def read_bounded(fd, limit):
    with os.fdopen(os.dup(fd), "rb") as source:
        data = source.read(limit + 1)
    if len(data) > limit:
        fail("Input too large")
    return data


def copy_entry(source_parent, name, destination, budget, depth=0):
    if depth > 64 or budget[0] <= 0:
        fail("Bundle entry/depth limit exceeded")
    budget[0] -= 1
    fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=source_parent)
    try:
        metadata = os.fstat(fd)
        if stat.S_ISDIR(metadata.st_mode):
            destination.mkdir(mode=0o755)
            for child in os.listdir(fd):
                copy_entry(fd, child, destination / child, budget, depth + 1)
            check_path(destination, directory=True)
        elif stat.S_ISREG(metadata.st_mode) and metadata.st_nlink == 1:
            budget[1] -= metadata.st_size
            if budget[1] < 0:
                fail("Bundle byte limit exceeded")
            mode = 0o555 if metadata.st_mode & 0o111 else 0o444
            target = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode)
            try:
                with os.fdopen(os.dup(fd), "rb") as source, os.fdopen(os.dup(target), "wb") as output:
                    remaining = metadata.st_size
                    while remaining:
                        chunk = source.read(min(1 << 20, remaining))
                        if not chunk:
                            fail("Artifact changed during copy")
                        output.write(chunk)
                        remaining -= len(chunk)
                    if source.read(1):
                        fail("Artifact grew during copy")
                os.fsync(target)
                trusted_fd(target)
            finally:
                os.close(target)
        else:
            fail("Bundle symlinks, hardlinks and special entries are prohibited")
    finally:
        os.close(fd)


def run(*arguments):
    subprocess.run(arguments, check=True, env=ENV, stdin=subprocess.DEVNULL, timeout=180)


def sha256(path):
    fd = open_path(path, protected=True)
    try:
        digest = hashlib.sha256()
        with os.fdopen(os.dup(fd), "rb") as stream:
            for block in iter(lambda: stream.read(1 << 20), b""):
                digest.update(block)
        return digest.hexdigest()
    finally:
        os.close(fd)


def write_new(path, data, mode):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode)
    try:
        with os.fdopen(os.dup(fd), "wb") as output:
            output.write(data)
        os.fsync(fd)
        fcntl.fcntl(fd, fcntl.F_FULLFSYNC)
        trusted_fd(fd)
    finally:
        os.close(fd)


def console_uid():
    """Resolve the actual active console account; never trust installer environment."""
    system = ctypes.CDLL("/System/Library/Frameworks/SystemConfiguration.framework/SystemConfiguration")
    core = ctypes.CDLL("/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation")
    pointer = ctypes.c_void_p
    system.SCDynamicStoreCopyConsoleUser.argtypes = [
        pointer, ctypes.POINTER(ctypes.c_uint), ctypes.POINTER(ctypes.c_uint),
    ]
    system.SCDynamicStoreCopyConsoleUser.restype = pointer
    core.CFRelease.argtypes = [pointer]
    uid, gid = ctypes.c_uint(), ctypes.c_uint()
    name = system.SCDynamicStoreCopyConsoleUser(None, ctypes.byref(uid), ctypes.byref(gid))
    if not name:
        fail("No active console account")
    core.CFRelease(name)
    try:
        account = pwd.getpwuid(uid.value)
    except KeyError:
        fail("Console account does not exist")
    if uid.value < 501 or account.pw_uid != uid.value or account.pw_gid != gid.value or (
        account.pw_name in ("root", "loginwindow", "_mbsetupuser")
        or account.pw_name.startswith("_")
    ):
        fail("Console account is not eligible")
    return uid.value


def enrollment_snapshot(uid):
    """Check all records for this UID without repairing interrupted/malformed state."""
    if not os.path.lexists(STATE):
        return None
    check_path(STATE, directory=True)
    if STATE.stat().st_mode & 0o077:
        fail("Unsafe enrollment directory permissions")
    for name in (f"enrollment-pending-{uid}.json", f"request-key-pending-{uid}.json"):
        if os.path.lexists(STATE / name):
            fail("Interrupted enrollment requires explicit administrator recovery")
    result = []
    for kind in ("request-key", "enrollment-permit"):
        path = STATE / f"{kind}-{uid}.json"
        if not os.path.lexists(path):
            continue
        fd = open_path(path, protected=True)
        try:
            metadata = os.fstat(fd)
            if metadata.st_mode & 0o077:
                fail("Unsafe enrollment record permissions")
            data = read_bounded(fd, 512)
            record = json.loads(data, object_pairs_hook=strict_object)
            fields = {"version", "uid", "public_key"} if kind == "request-key" else {"version", "uid"}
            if not isinstance(record, dict) or set(record) != fields or (
                type(record["version"]) is not int or record["version"] != 1
                or type(record["uid"]) is not int or record["uid"] != uid
            ):
                fail("Malformed enrollment record")
            if kind == "request-key" and (
                not isinstance(record["public_key"], str)
                or not re.fullmatch("04[0-9a-f]{128}", record["public_key"])
            ):
                fail("Malformed enrollment public key")
            result.append((kind, metadata.st_dev, metadata.st_ino, data))
        finally:
            os.close(fd)
    if len(result) > 1:
        fail("Conflicting enrollment key and permit")
    return tuple(result)


def authorize_enrollment(uid):
    """Administrator installation authorizes exactly the current console UID."""
    existing = enrollment_snapshot(uid)
    if existing:
        return
    if not os.path.lexists(STATE):
        STATE.mkdir(mode=0o700)
        check_path(STATE, directory=True)
        parent = open_path(STATE.parent, protected=True, directory=True)
        try:
            os.fsync(parent)
            fcntl.fcntl(parent, fcntl.F_FULLFSYNC)
        finally:
            os.close(parent)
    pending = STATE / f"enrollment-pending-{uid}.json"
    permit = STATE / f"enrollment-permit-{uid}.json"
    # A crash while staging leaves a marker that neither installer nor helper clears.
    write_new(pending, json.dumps({"version": 1, "uid": uid}, sort_keys=True).encode() + b"\n", 0o600)
    fd = open_path(STATE, protected=True, directory=True)
    try:
        os.fsync(fd)
        fcntl.fcntl(fd, fcntl.F_FULLFSYNC)
        os.rename(pending, permit)
        os.fsync(fd)
        fcntl.fcntl(fd, fcntl.F_FULLFSYNC)
    finally:
        os.close(fd)


def all_enrollment_snapshot():
    if not os.path.lexists(STATE):
        return None
    check_path(STATE, directory=True)
    if STATE.stat().st_mode & 0o077:
        fail("Unsafe enrollment directory permissions")
    users = set()
    entries = os.listdir(STATE)
    if len(entries) > 1024:
        fail("Too many enrollment entries")
    for name in entries:
        if not name.startswith(("enrollment-", "request-key-")):
            continue
        match = re.fullmatch("(request-key|enrollment-permit)-([1-9][0-9]*)\\.json", name)
        if match is None:
            fail("Interrupted or unexpected enrollment entry requires administrator recovery")
        uid = int(match[2])
        if uid < 501 or uid > 0xFFFFFFFF:
            fail("Invalid enrollment account")
        users.add(uid)
    return tuple((uid, enrollment_snapshot(uid)) for uid in sorted(users))


def journal_snapshot():
    if not os.path.lexists(STATE):
        return None
    check_path(STATE, directory=True)
    if STATE.stat().st_mode & 0o077:
        fail("Unsafe journal directory permissions")
    journal = STATE / "requests.journal"
    if not os.path.lexists(journal):
        return None
    fd = open_path(journal, protected=True)
    try:
        metadata = os.fstat(fd)
        if metadata.st_mode & 0o077:
            fail("Unsafe journal permissions")
        return metadata.st_dev, metadata.st_ino, metadata.st_size, sha256(journal)
    finally:
        os.close(fd)


def daemon_plist():
    return plistlib.dumps({
        "Label": LABEL, "ProgramArguments": [str(HELPER), "--serve"],
        "RunAtLoad": True, "KeepAlive": False, "ThrottleInterval": 10,
        "AssociatedBundleIdentifiers": ["dev.lennolium.swiftguard"],
        "ExitTimeOut": 40, "Umask": 63, "ProcessType": "Background",
    })


def install(release, approved_manifest_sha256):
    if sys.platform != "darwin" or os.geteuid() != 0:
        fail("macOS and explicit administrator approval are required")
    if not re.fullmatch("[0-9a-f]{64}", approved_manifest_sha256):
        fail("Explicit approved manifest digest required")
    os.umask(0o022)
    source = open_path(release, directory=True)
    stages = []
    lock = None
    service_lock = None
    try:
        manifest_fd = os.open("production-manifest.json", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=source)
        try:
            if not stat.S_ISREG(os.fstat(manifest_fd).st_mode):
                fail("Manifest must be a regular file")
            manifest_bytes = read_bounded(manifest_fd, 4096)
            if hashlib.sha256(manifest_bytes).hexdigest() != approved_manifest_sha256:
                fail("Manifest changed after administrator approval")
            manifest = decode_manifest(manifest_bytes)
        finally:
            os.close(manifest_fd)
        for parent in (BASE.parent, HELPER.parent, PLIST.parent):
            check_path(parent, directory=True)
        if not os.path.lexists(BASE):
            BASE.mkdir(mode=0o755)
        check_path(BASE, directory=True)
        lock_path = BASE / "production-install.lock"
        lock = os.open(lock_path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
        trusted_fd(lock)
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        for target in (APP, HELPER, LEGACY_HELPER, PLIST, TRUST):
            if os.path.lexists(target):
                check_path(target, directory=(target == APP))
        if os.path.lexists(RUNTIME):
            check_path(RUNTIME, directory=True)
            if os.path.lexists(RUNTIME / "service.lock"):
                check_path(RUNTIME / "service.lock")
        # Validate journal metadata now, but snapshot contents only after the daemon has stopped.
        journal_snapshot()
        authorized_uid = console_uid()
        all_enrollment_snapshot()
        for parent in (BASE, HELPER.parent, PLIST.parent):
            stage = parent / (".swiftguard-stage-" + uuid.uuid4().hex)
            stage.mkdir(mode=0o700)
            check_path(stage, directory=True)
            stages.append(stage)
        app_stage, helper_stage, plist_stage = stages
        staged_app = app_stage / "swiftGuard.app"
        staged_helper = helper_stage / "swiftguardhelper"
        budget = [MAX_ENTRIES, MAX_BYTES]
        copy_entry(source, manifest["app_bundle"], staged_app, budget)
        copy_entry(source, manifest["helper_binary"], staged_helper, budget)
        if sha256(staged_helper) != manifest["helper_sha256"]:
            fail("Transferred helper digest differs from approved manifest")
        if not os.stat(staged_helper).st_mode & 0o111:
            fail("Helper is not executable")
        for artifact, pin, verifier in (
            (staged_helper, manifest["helper_cdhash"], "--verify-production-helper"),
            (staged_app, manifest["app_cdhash"], "--verify-production-install"),
        ):
            run("/usr/bin/codesign", "--verify", "--deep", "--strict", "-R", '=cdhash H"' + pin + '"', str(artifact))
            # The digest above authorizes this exact helper binary to run as root.
            # Reuse the daemon's immutable-tree, hardened-flags and entitlement verifier.
            run(str(staged_helper), verifier, str(artifact), pin)
        info = staged_app / "Contents/Info.plist"
        fd = open_path(info, protected=True)
        try:
            properties = plistlib.loads(read_bounded(fd, 1 << 20))
        finally:
            os.close(fd)
        if properties.get("CFBundleIdentifier") != "dev.lennolium.swiftguard" or properties.get(
            "CFBundleExecutable"
        ) != "swiftGuard":
            fail("Unexpected app bundle identity")
        write_new(app_stage / "production-trust.json", json.dumps({
            "version": 2, "app_profile": "certificate_pinned_v1", "app_bundle": str(APP),
            "app_cdhash": manifest["app_cdhash"], "helper_binary": str(HELPER),
            "service_uid": authorized_uid,
        }, sort_keys=True).encode() + b"\n", 0o644)
        write_new(plist_stage / "daemon.plist", daemon_plist(), 0o644)
        # No service disruption occurs before every artifact and target has passed validation.
        active = subprocess.run(
            ["/bin/launchctl", "print", "system/" + LABEL],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=ENV, check=False,
        )
        if active.returncode == 0:
            run("/bin/launchctl", "bootout", "system/" + LABEL)
        if os.path.lexists(RUNTIME):
            check_path(RUNTIME, directory=True)
            lock_file = RUNTIME / "service.lock"
            if os.path.lexists(lock_file):
                service_lock = open_path(lock_file, protected=True)
                deadline = time.monotonic() + 45
                while True:
                    try:
                        fcntl.flock(service_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                        break
                    except BlockingIOError:
                        if time.monotonic() >= deadline:
                            fail("Service has not stopped; deployment aborted")
                        time.sleep(0.1)
        before = journal_snapshot()
        enrollment_before = all_enrollment_snapshot()
        # Each rename is atomic on its destination volume. Cross-artifact failure keeps
        # launchd stopped; trust is committed last and is never silently rolled back.
        if os.path.lexists(APP):
            os.rename(APP, app_stage / "previous.app")
        os.rename(staged_app, APP)
        os.replace(staged_helper, HELPER)
        os.replace(plist_stage / "daemon.plist", PLIST)
        os.replace(app_stage / "production-trust.json", TRUST)
        if os.path.lexists(LEGACY_HELPER):
            check_path(LEGACY_HELPER)
            os.rename(LEGACY_HELPER, helper_stage / "previous-helper")
        for parent in (BASE, HELPER.parent, PLIST.parent):
            fd = open_path(parent, protected=True, directory=True)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        if journal_snapshot() != before:
            fail("Journal changed unexpectedly; service remains stopped")
        if console_uid() != authorized_uid or all_enrollment_snapshot() != enrollment_before:
            fail("Console account or enrollment changed; service remains stopped")
        authorize_enrollment(authorized_uid)
        if service_lock is not None:
            os.close(service_lock)
            service_lock = None
        run("/bin/launchctl", "enable", "system/" + LABEL)
        run("/bin/launchctl", "bootstrap", "system", str(PLIST))
        run("/bin/launchctl", "print", "system/" + LABEL)
        print("Installed exact locally pinned build. Open: " + str(APP))
    finally:
        os.close(source)
        if service_lock is not None:
            os.close(service_lock)
        for stage in reversed(stages):
            shutil.rmtree(stage)
        if lock is not None:
            os.close(lock)


if __name__ == "__main__":
    try:
        if len(sys.argv) != 3:
            fail("Use install_production.sh with one absolute release directory")
        install(sys.argv[1], sys.argv[2])
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print("Production installation failed: " + str(error), file=sys.stderr)
        sys.exit(1)
