"""SYSTEM watchdog: three local failures before restart, no interactive shell required."""
import ctypes as c
from ctypes import wintypes as w
import datetime as dt
import json
import msvcrt
from pathlib import Path
import subprocess
import sys
import time
import urllib.request


def rotate(path, maximum):
    if not path.exists() or path.stat().st_size <= maximum:
        return False
    for i in range(4, 0, -1):
        old = Path(str(path) + f".{i}")
        if old.exists():
            old.replace(Path(str(path) + f".{i+1}"))
    path.replace(Path(str(path) + ".1"))
    return True


def service_state(name):
    api = c.WinDLL("advapi32", use_last_error=True)
    api.OpenSCManagerW.argtypes = [w.LPCWSTR, w.LPCWSTR, w.DWORD]
    api.OpenSCManagerW.restype = w.HANDLE
    api.OpenServiceW.argtypes = [w.HANDLE, w.LPCWSTR, w.DWORD]
    api.OpenServiceW.restype = w.HANDLE
    api.QueryServiceStatus.argtypes = [w.HANDLE, c.c_void_p]
    api.CloseServiceHandle.argtypes = [w.HANDLE]
    manager = api.OpenSCManagerW(None, None, 1)
    if not manager:
        raise c.WinError(c.get_last_error())
    service = None
    try:
        service = api.OpenServiceW(manager, name, 4)
        if not service:
            raise c.WinError(c.get_last_error())
        status = (w.DWORD * 7)()
        if not api.QueryServiceStatus(service, status):
            raise c.WinError(c.get_last_error())
        return status[1]
    finally:
        if service:
            api.CloseServiceHandle(service)
        api.CloseServiceHandle(manager)


def control(action, name):
    result = subprocess.run(["sc.exe", action, name], capture_output=True, timeout=15,
                            creationflags=subprocess.CREATE_NO_WINDOW)
    if result.returncode not in (0, 1056, 1062):
        raise RuntimeError(f"Service {action} returned {result.returncode}")


def local_health():
    # Loopback checks must not depend on a user or machine HTTP proxy.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open("http://127.0.0.1:8000/health", timeout=8) as response:
            body = json.loads(response.read(65536))
            return response.status == 200 and body.get("status") == "ok" and body.get("backend") == "pytorch"
    except Exception:
        return False


def main():
    root = Path(sys.argv[1] if len(sys.argv) > 1 else r"C:\ProgramData\VSign")
    log = root / "logs/watchdog.log"
    state_file = root / "watchdog-state.json"

    def record(message):
        rotate(log, 1024 * 1024)
        with log.open("a", encoding="ascii") as stream:
            stream.write(dt.datetime.now().astimezone().isoformat() + " " + message + "\n")

    with (root / "watchdog.lock").open("a+b") as lock:
        if lock.tell() == 0:
            lock.write(b"0")
            lock.flush()
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            return 0
        try:
            # WinSW's wrapper log uses MinimalLock and can be rotated between writes.
            try:
                if rotate(root / "logs/VSignBackend.wrapper.log", 10 * 1024 * 1024):
                    record("Rotated the WinSW wrapper log.")
            except OSError:
                record("Wrapper log rotation deferred; file is temporarily busy.")
            try:
                previous = json.loads(state_file.read_text(encoding="utf-8"))
                failures = int(previous["failures"])
                grace_until = float(previous.get("startup_grace_until", 0))
            except (OSError, ValueError, KeyError):
                failures = 0
                grace_until = time.time() + 180
            kernel = c.WinDLL("kernel32")
            kernel.GetTickCount64.restype = c.c_ulonglong
            boot_grace = kernel.GetTickCount64() < 180000
            healthy = local_health()
            failures = 0 if healthy or boot_grace or time.time() < grace_until else failures + 1
            if failures >= 3:
                record(f"Backend failed {failures} consecutive checks; restarting VSignBackend.")
                control("stop", "VSignBackend")
                deadline = time.monotonic() + 35
                while service_state("VSignBackend") != 1 and time.monotonic() < deadline:
                    time.sleep(1)
                if service_state("VSignBackend") != 1:
                    raise RuntimeError("Backend did not stop within the watchdog deadline")
                control("start", "VSignBackend")
                failures = 0
                # CPU model loading can take over a minute under memory pressure.
                grace_until = time.time() + 180
            if service_state("cloudflared") == 1:
                record("cloudflared was stopped; starting the existing tunnel service.")
                control("start", "cloudflared")
            state = {"failures": failures, "healthy": healthy,
                     "startup_grace_until": grace_until,
                     "checked_at": dt.datetime.now().astimezone().isoformat()}
            temporary = state_file.with_suffix(".tmp")
            temporary.write_text(json.dumps(state), encoding="ascii")
            temporary.replace(state_file)
            print(json.dumps(state))
            return 0
        except Exception as exc:
            record("Watchdog failed: " + type(exc).__name__)
            return 1
        finally:
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)


if __name__ == "__main__":
    raise SystemExit(main())
