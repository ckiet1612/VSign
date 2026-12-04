"""Read only approved variables from a running 64-bit Windows backend process."""
import ctypes as c
from ctypes import wintypes as w
import json
import sys

SAFE_NAMES = {"CLOUDFLARE_TURN_KEY_FILE", "INFERENCE_TOKEN_SECRET_FILE", "MODAL_GPU_POLICY_FILE",
              "RUNTIME_ROLE", "PYTORCH_DEVICE", "DATABASE_URL", "APP_ENV", "ALLOWED_ORIGINS",
              "AUTH_REQUIRED", "AUTH_COOKIE_SECURE", "LOCAL_ADMIN_ENABLED", "INFERENCE_HOST",
              "INFERENCE_PORT", "INFERENCE_BACKEND", "MODEL_VERSION", "INPUT_FRAMING",
              "CONFIDENCE_THRESHOLD", "MARGIN_THRESHOLD", "LEAD_THRESHOLD", "LABELS_VERIFIED",
              "DATABASE_AUTO_CREATE", "MODEL_DEPLOYMENT_WORKER", "COLLECTION_ENABLED", "DEV_TEST_ENABLED"}


def inspect(pid):
    if c.sizeof(c.c_void_p) != 8:
        raise RuntimeError("Use 64-bit Python to inspect the 64-bit backend")
    kernel = c.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]
    kernel.OpenProcess.restype = w.HANDLE
    kernel.ReadProcessMemory.argtypes = [w.HANDLE, c.c_void_p, c.c_void_p, c.c_size_t, c.POINTER(c.c_size_t)]
    kernel.ReadProcessMemory.restype = w.BOOL
    kernel.CloseHandle.argtypes = [w.HANDLE]
    handle = kernel.OpenProcess(0x0400 | 0x0010, False, pid)
    if not handle:
        raise c.WinError(c.get_last_error())

    def read(address, count):
        buffer = c.create_string_buffer(count)
        actual = c.c_size_t()
        if not kernel.ReadProcessMemory(handle, address, buffer, count, c.byref(actual)):
            raise c.WinError(c.get_last_error())
        return buffer.raw[:actual.value]

    try:
        basic = c.create_string_buffer(48)
        query = c.WinDLL("ntdll").NtQueryInformationProcess
        query.argtypes = [w.HANDLE, w.DWORD, c.c_void_p, w.ULONG, c.c_void_p]
        if query(handle, 0, basic, 48, None) != 0:
            raise RuntimeError("Could not inspect process information")
        peb = int.from_bytes(basic.raw[8:16], "little")
        parameters = int.from_bytes(read(peb + 0x20, 8), "little")
        environment = int.from_bytes(read(parameters + 0x80, 8), "little")
        raw = bytearray()
        for offset in range(0, 131072, 256):
            raw.extend(read(environment + offset, 256))
            end = next((i for i in range(0, len(raw) - 2, 2) if raw[i:i+4] == b"\0\0\0\0"), None)
            if end is not None:
                # Do not decode memory after the environment terminator.
                text = raw[:end].decode("utf-16-le")
                break
        else:
            raise RuntimeError("Environment block exceeded the inspection limit")
        values = dict(entry.split("=", 1) for entry in text.split("\0\0", 1)[0].split("\0") if "=" in entry and not entry.startswith("="))
        return {"pid": pid, "environment": {k: values.get(k) for k in sorted(SAFE_NAMES)},
                "direct_secret_present": bool(values.get("INFERENCE_TOKEN_SECRET")),
                "direct_turn_key_present": bool(values.get("CLOUDFLARE_TURN_KEY_ID") or values.get("CLOUDFLARE_TURN_API_TOKEN"))}
    finally:
        kernel.CloseHandle(handle)


if __name__ == "__main__":
    print(json.dumps(inspect(int(sys.argv[1]))))
