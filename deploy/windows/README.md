# Existing Windows fallback runtime

These scripts repair an existing full VSign backend. They reuse its database,
model, Python environment, tunnel token and Cloudflare route. They do not create
accounts, tunnels, DNS records or TURN keys, and do not deploy Modal.

## Install

Run elevated Windows PowerShell after backing up and stopping the old listener.
The resource directory must contain the existing `.venv-windows`, `data`, model
artifacts and `tmp/windows-setup/cloudflared.exe`. Keep that directory and the
source checkout available to SYSTEM at boot, outside cloud-synchronized folders.

Download [WinSW.NET4.exe v2.12.0](https://github.com/winsw/winsw/releases/tag/v2.12.0)
from the official release. The installer checks SHA-256
`923111c7142b3dc783a3c722b19b8a21bcb78222d7a136ac33f0ca8a29f4cb66`.

```powershell
& .\deploy\windows\install.ps1 -ResourceRoot D:\VSign -WinSwPath C:\path\WinSW.NET4.exe -Device cpu
```

Use `-Device cuda` only on a machine with a compatible NVIDIA GPU and CUDA-enabled
PyTorch. The inspected Windows laptop has Intel graphics and CPU-only PyTorch;
installing a CUDA wheel cannot supply the missing hardware.

Preflight checks require the existing model checksum and shared inference-secret
fingerprint. Secrets must be provisioned locally, never passed as command-line
values or committed. `data/cloudflare-turn.json` contains exactly `key_id` and
`api_token`, is smaller than 4 KB, is not linked, and has no BOM. The inference
secret is one ASCII line without BOM. Only SYSTEM and Administrators can read
the runtime secret files after installation.

The installer refuses occupied ports and existing services rather than stopping
unrelated processes or silently replacing their configuration. It makes SQLite
backup-API snapshots before changing permissions, policy, power or services.
For an existing installation, inspect the saved XML and backup before applying
an explicit configuration update; do not reinstall over running services.

## Runtime

- `VSignBackend`: WinSW 2.12.0, Automatic, LocalSystem, full PyTorch backend on
  `127.0.0.1:8000`, WebSocket maximum 6 MiB. The child environment is in
  `C:\ProgramData\VSign\bin\VSignBackend.xml`; the three secret/policy settings
  contain absolute file paths. `RUNTIME_ROLE` is not set. ALLOWED_ORIGINS is read
  directly from `scripts/run_public_local.sh`.
- `cloudflared`: the existing executable and token, Automatic, LocalSystem,
  HTTP/2, metrics on `127.0.0.1:20241`. No new tunnel or route is created.
- Both services restart after 5 s, 5 s and then 30 s, resetting the failure count
  after a day. WinSW checks the previous child's service identity before cleaning
  up an orphan process tree when the wrapper itself crashes.
- A persistent, loopback-only Windows portproxy forwards `127.0.0.1:8080` to
  `127.0.0.1:8000`, preserving the existing remotely managed Cloudflare origin.
  IP Helper remains Automatic. Do not expose either port on all interfaces.
- `VSign-HealthWatchdog`: SYSTEM at startup and every minute. Three consecutive
  local failures restart the backend; a stopped tunnel service is started.
  A 180-second grace period after boot or restart lets the CPU model load under memory
  pressure. HTTP loopback checks bypass proxies. A file lock prevents overlaps,
  state is replaced atomically, and interventions are logged.
- `VSign-StartupProbe`: SYSTEM at startup. It checks public/local HTTP status,
  CORS, TURN, the actual backend process environment and the ability to create
  a temporary file beside the Modal policy. It records whether an interactive
  user was already logged in and whether recovery completed within 180 seconds
  of boot. A manual run while logged in is not a no-login reboot test.
- Modal policy is `C:\ProgramData\VSign\modal-gpu-enabled`, initially exactly
  `off`, outside the repository. SYSTEM can write and replace files in its parent.
  TURN fallback is only `stun:stun.l.google.com:19302`.
- AC sleep and hibernation timeouts are zero; closing the lid on AC does nothing.
  Fast Startup is disabled. Default Update Active Hours are 08:00 to 02:00 local
  time (18 hours), configurable with the installer parameters. Battery behavior
  and Windows Update installation remain available.

Logs and backups are under `C:\ProgramData\VSign`. Backend stdout/stderr rotate
at 10 MiB with five backups; cloudflared uses its built-in rolling log directory.
The watchdog also rotates the WinSW wrapper log at 10 MiB with five backups.
Watchdog intervention logs rotate at 1 MiB with five backups. The original
logon-only `VSign-WindowsHost` task is retained but disabled.

## Checks and maintenance

The web frontend remembers a successful Windows failover for the current browser
tab, including reloads. It keeps the same database after F5 rather than waiting
for the unavailable Mac again. A fresh tab session starts with the primary Mac;
the selection contains only backend URLs, never credentials. If browser storage
is blocked, failover still works for the current page.

```powershell
# Use the existing Python environment, from this source checkout.
$env:PYTHONPATH = 'services\inference;.'
D:\VSign\.venv-windows\Scripts\python.exe -m pytest tests/test_pytorch_backend.py tests/test_negative_backends.py tests/test_modal_gpu_policy.py tests/test_counter_display.py -q
D:\VSign\.venv-windows\Scripts\python.exe deploy/windows/check_runtime.py --minutes 30 --output C:\ProgramData\VSign\logs\stability.jsonl
Start-ScheduledTask VSign-StartupProbe
Get-Content C:\ProgramData\VSign\logs\startup-probe-latest.json
```

The HTTP checker sends no cookie. It expects health 200 and auth/token/policy 401
with the production CORS origin and credentials header. Its output contains no
TURN credentials or authentication secrets. An intentional network interruption
will produce failed public samples; report those separately from other failures.

`test_network.ps1` disables the explicitly selected adapter for 60 seconds and
reenables it in `finally`. Before running it, create an independent SYSTEM
restore task using the same script with `-RestoreOnly`, triggered a few minutes
later and at startup. Remove those temporary test tasks only after verifying
connectivity. This operation interrupts this computer's network connection.

For the mandatory no-login reboot check, first save open work. Reboot without
forcing applications closed, leave the machine at the sign-in screen for at
least three minutes, and check health from an independent connection. Inspect
`startup-probe-latest.json` after login. Only `no_login_boot_test_passed: true`
constitutes a successful automated no-login startup check.

Windows automatic restart sign-on (ARSO) can create a locked user session before
anyone unlocks the sign-in screen. That makes `interactive_user_present` true,
so the probe correctly refuses to count that run as a no-login test. For a strict
test, save the original presence and DWORD value of
`HKLM\SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\System\DisableAutomaticRestartSignOn`
in the restricted backup directory, temporarily set it to `1`, and reboot.
After collecting the result, restore the original value, or remove only that
value if it was originally absent. The probe records whether this policy was
disabled and explains why the no-login check passed or failed. See
[Microsoft's ARSO documentation](https://learn.microsoft.com/en-us/windows-server/identity/ad-ds/manage/component-updates/winlogon-automatic-restart-sign-on--arso-).

Set BIOS **Restore on AC Power Loss = Power On** manually, where supported.
Prefer wired networking. Keep this machine plugged in. BIOS/power-loss behavior,
a physical cable test, Mac shutdown/failover, the web Modal switch, and a real
counter display across two networks require separate operator verification.

## Source history on the inspected machine

The original `D:\VSign` checkout has local edits and history that cannot be
fast-forwarded to GitHub main. It remains intact, along with a stash and a
restricted backup. The runtime source is the isolated worktree
`D:\VSign\.worktrees\windows-fallback-runtime`, branch
`feat/windows-fallback-runtime`, based on upstream `e4e9dd0` (includes CUDA FP16,
Modal policy and Cloudflare TURN). Resource paths still point to `D:\VSign`.
Both databases were backed up; the runtime continues using
`D:\VSign\data\vsign-platform.db`, the database selected by the latest original
launcher. No database or model was replaced. `best.pt`, labels and calibration
exist and the model checksum matches; `summary.json` was absent.

Service-wrapper behavior follows [WinSW's XML configuration](https://github.com/winsw/winsw/blob/v2.12.0/doc/xmlConfigFile.md)
and its [orphan cleanup extension](https://winsw.github.io/v2/doc/extensions/runawayProcessKiller/).
