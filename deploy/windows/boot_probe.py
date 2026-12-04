"""Startup-task evidence; never writes a secret or TURN credential to its report."""
import asyncio
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import xml.etree.ElementTree as ET

from check_runtime import sample
from inspect_environment import inspect


def main():
    runtime = Path(sys.argv[1] if len(sys.argv) > 1 else r"C:\ProgramData\VSign")
    config = ET.parse(runtime / "bin/VSignBackend.xml").getroot()
    environment = {item.attrib["name"]: item.attrib["value"] for item in config.findall("env")}
    os.environ.update(environment)
    sys.path[:0] = environment["PYTHONPATH"].split(";")
    os.environ.pop("RUNTIME_ROLE", None)
    os.environ.pop("INFERENCE_TOKEN_SECRET", None)
    os.environ.pop("CLOUDFLARE_TURN_KEY_ID", None)
    os.environ.pop("CLOUDFLARE_TURN_API_TOKEN", None)
    query = r"""
$os=Get-CimInstance Win32_OperatingSystem
$cs=Get-CimInstance Win32_ComputerSystem
$p=Get-NetTCPConnection -LocalAddress 127.0.0.1 -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue
$arso=Get-ItemPropertyValue -LiteralPath 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\System' -Name DisableAutomaticRestartSignOn -ErrorAction SilentlyContinue
[pscustomobject]@{
    boot_time=$os.LastBootUpTime.ToString('o')
    interactive_user_present=[bool]$cs.UserName
    automatic_restart_sign_on_disabled=($arso -eq 1)
    backend_pid=$p.OwningProcess
} | ConvertTo-Json -Compress
"""
    started = time.monotonic()
    result = {"probe_started": dt.datetime.now().astimezone().isoformat()}
    while True:
        row = sample("https://api-windows.vsign.io.vn")
        if row["ok"] or time.monotonic() - started >= 180:
            break
        time.sleep(5)
    result["http"] = row
    facts = json.loads(subprocess.check_output(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", query], text=True))
    result.update(facts)
    secret = Path(environment["INFERENCE_TOKEN_SECRET_FILE"]).read_bytes().strip()
    result["secret_length"] = len(secret)
    result["secret_sha256_prefix"] = hashlib.sha256(secret).hexdigest()[:12]
    if facts.get("backend_pid"):
        result["backend_process"] = inspect(int(facts["backend_pid"]))
    try:
        from app.config import _cloudflare_turn_env
        from app.display_ice import DisplayIceServers
        key, token = _cloudflare_turn_env()
        grant = asyncio.run(DisplayIceServers((), key, token).current())
        result["turn"] = {"key_loaded": bool(key), "servers": len(grant.servers),
                          "urls": sorted({url.split("?")[0] for server in grant.servers for url in server["urls"]})}
    except Exception as exc:
        result["turn"] = {"error_type": type(exc).__name__}
    policy = Path(environment["MODAL_GPU_POLICY_FILE"])
    result["modal_off"] = policy.read_text(encoding="ascii").strip() == "off"
    with tempfile.NamedTemporaryFile(dir=policy.parent, prefix=".permission-probe-", delete=False) as stream:
        probe = Path(stream.name)
    probe.unlink()
    result["policy_directory_writable"] = True
    result["elapsed_seconds"] = round(time.monotonic() - started, 1)
    boot = dt.datetime.fromisoformat(facts["boot_time"])
    result["seconds_since_boot"] = round((dt.datetime.now().astimezone() - boot).total_seconds(), 1)
    result["passed"] = bool(row["ok"] and result["modal_off"] and result["turn"].get("servers", 0) > 0
                            and result["secret_length"] == 64 and result["secret_sha256_prefix"] == "6aa4623be037")
    result["no_login_boot_test_passed"] = bool(result["passed"] and not facts["interactive_user_present"] and result["seconds_since_boot"] <= 180)
    if not result["passed"]:
        result["no_login_boot_test_reason"] = "Runtime checks failed."
    elif facts["interactive_user_present"]:
        result["no_login_boot_test_reason"] = "A user session already exists; check automatic restart sign-on or early login."
    elif result["seconds_since_boot"] > 180:
        result["no_login_boot_test_reason"] = "Runtime checks completed more than 180 seconds after boot."
    else:
        result["no_login_boot_test_reason"] = "Runtime checks passed within 180 seconds without a user session."
    output = runtime / "logs/startup-probe-latest.json"
    temporary = output.with_suffix(".tmp")
    temporary.write_text(json.dumps(result, indent=2), encoding="utf-8")
    temporary.replace(output)
    historical = output.with_name("startup-probe-" + dt.datetime.now().strftime("%Y%m%d-%H%M%S") + ".json")
    historical.write_bytes(output.read_bytes())
    print(json.dumps({"passed": result["passed"], "no_login_boot_test_passed": result["no_login_boot_test_passed"], "report": str(output)}))
    return 0 if result["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
