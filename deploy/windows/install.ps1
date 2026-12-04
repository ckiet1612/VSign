#Requires -RunAsAdministrator
param(
    [Parameter(Mandatory=$true)][string]$ResourceRoot,
    [Parameter(Mandatory=$true)][string]$WinSwPath,
    [string]$RuntimeRoot = 'C:\ProgramData\VSign',
    [ValidateSet('cpu','cuda')][string]$Device = 'cpu',
    [ValidateRange(0,23)][int]$ActiveHoursStart = 8,
    [ValidateRange(0,23)][int]$ActiveHoursEnd = 2
)
$ErrorActionPreference = 'Stop'
$repoRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..\..')).Path
$ResourceRoot = (Resolve-Path -LiteralPath $ResourceRoot).Path
$python = Join-Path $ResourceRoot '.venv-windows\Scripts\python.exe'
& $python (Join-Path $PSScriptRoot 'validate_runtime.py') --resource-root $ResourceRoot
if ($LASTEXITCODE -ne 0) { throw 'Existing resource validation failed; no services were changed.' }
$expectedWinSwHash = '923111C7142B3DC783A3C722B19B8A21BCB78222D7A136AC33F0CA8A29F4CB66'
if ((Get-FileHash -LiteralPath $WinSwPath -Algorithm SHA256).Hash -ne $expectedWinSwHash) {
    throw 'Expected the official WinSW.NET4.exe v2.12.0 binary; checksum mismatch.'
}
if (Get-NetTCPConnection -State Listen -LocalPort 8000,8080 -ErrorAction SilentlyContinue) {
    throw 'Stop the existing VSign listener before installation; no unrelated processes are stopped automatically.'
}
foreach ($name in @('VSignBackend','cloudflared')) {
    if (Get-Service $name -ErrorAction SilentlyContinue) { throw "$name already exists; inspect and update its configuration explicitly." }
}
New-Item -ItemType Directory -Path $RuntimeRoot -Force | Out-Null
& icacls.exe $RuntimeRoot /inheritance:r /grant:r '*S-1-5-18:(OI)(CI)F' '*S-1-5-32-544:(OI)(CI)F' | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'Could not restrict runtime directory ACL.' }
$bin = Join-Path $RuntimeRoot 'bin'
$logs = Join-Path $RuntimeRoot 'logs'
$backup = Join-Path $RuntimeRoot ('backups\install-' + (Get-Date -Format 'yyyyMMdd-HHmmss'))
foreach ($dir in @($bin,$logs,$backup)) { New-Item -ItemType Directory -Path $dir -Force | Out-Null }
# Keep consistent SQLite backups and configuration copies before changing permissions or policy.
$env:VSIGN_BACKUP_ROOT = $backup
$env:VSIGN_RESOURCE_ROOT = $ResourceRoot
@'
import os,pathlib,sqlite3,shutil
root=pathlib.Path(os.environ['VSIGN_RESOURCE_ROOT']); backup=pathlib.Path(os.environ['VSIGN_BACKUP_ROOT'])
for p in (root/'data').iterdir():
    if not p.is_file(): continue
    target=backup/p.name
    if p.suffix=='.db':
        src=sqlite3.connect(p.resolve().as_uri()+'?mode=ro',uri=True);dst=sqlite3.connect(target)
        src.backup(dst);dst.close();src.close()
    else: shutil.copy2(p,target)
'@ | & $python -
if ($LASTEXITCODE -ne 0) { throw 'Database/configuration backup failed.' }
& powercfg.exe /query | Out-File -LiteralPath (Join-Path $backup 'power-before.txt')
& reg.exe export 'HKLM\SYSTEM\CurrentControlSet\Control\Session Manager\Power' (Join-Path $backup 'power-before.reg') /y | Out-Null
& reg.exe export 'HKLM\SOFTWARE\Microsoft\WindowsUpdate\UX\Settings' (Join-Path $backup 'update-before.reg') /y | Out-Null
$oldTask = Get-ScheduledTask -TaskName 'VSign-WindowsHost' -ErrorAction SilentlyContinue
if ($oldTask) {
    Export-ScheduledTask -InputObject $oldTask | Out-File -LiteralPath (Join-Path $backup 'old-startup-task.xml')
    Disable-ScheduledTask -InputObject $oldTask | Out-Null
}
foreach ($name in @('cloudflare-turn.json','inference-token-secret','cloudflare-tunnel-token')) {
    $acl = New-Object Security.AccessControl.FileSecurity
    $acl.SetAccessRuleProtection($true,$false)
    $systemSid = New-Object Security.Principal.SecurityIdentifier('S-1-5-18')
    $adminSid = New-Object Security.Principal.SecurityIdentifier('S-1-5-32-544')
    $acl.SetOwner($adminSid)
    $acl.AddAccessRule((New-Object Security.AccessControl.FileSystemAccessRule($systemSid,'Read','Allow')))
    $acl.AddAccessRule((New-Object Security.AccessControl.FileSystemAccessRule($adminSid,'FullControl','Allow')))
    Set-Acl -LiteralPath (Join-Path $ResourceRoot "data\$name") -AclObject $acl
}
$policy = Join-Path $RuntimeRoot 'modal-gpu-enabled'
[IO.File]::WriteAllText($policy, 'off')
$sourceWrapper = (Resolve-Path -LiteralPath $WinSwPath).Path
$wrapper = Join-Path $bin 'VSignBackend.exe'
if ($sourceWrapper -ne $wrapper) { Copy-Item -LiteralPath $sourceWrapper -Destination $wrapper }
$cloudflared = Join-Path $bin 'cloudflared.exe'
Copy-Item -LiteralPath (Join-Path $ResourceRoot 'tmp\windows-setup\cloudflared.exe') -Destination $cloudflared
$launchScript = Get-Content -LiteralPath (Join-Path $repoRoot 'scripts\run_public_local.sh') -Raw
$originMatch = [regex]::Match($launchScript, 'export ALLOWED_ORIGINS="([^"]+)"')
if (-not $originMatch.Success) { throw 'Could not read the exact Mac ALLOWED_ORIGINS.' }
$model = Join-Path $ResourceRoot 'ml\artifacts\sales30_personal_v3_bodycrop_curated'
$environment = [ordered]@{
    PYTHONPATH="$(Join-Path $repoRoot 'services\inference');$repoRoot"
    PYTHONUNBUFFERED='1'; PYTHONIOENCODING='utf-8'
    APP_ENV='production'; AUTH_REQUIRED='true'; AUTH_COOKIE_SECURE='true'; LOCAL_ADMIN_ENABLED='false'
    DATABASE_URL=('sqlite:///' + (Join-Path $ResourceRoot 'data\vsign-platform.db').Replace('\','/'))
    DATABASE_AUTO_CREATE='false'; MODEL_DEPLOYMENT_WORKER='false'; COLLECTION_ENABLED='false'; DEV_TEST_ENABLED='false'
    INFERENCE_HOST='127.0.0.1'; INFERENCE_PORT='8000'; INFERENCE_BACKEND='pytorch'; PYTORCH_DEVICE=$Device
    PYTORCH_MODEL_PATH=(Join-Path $model 'best.pt'); LABEL_MAP_PATH=(Join-Path $model 'labels.json')
    DECISION_POLICY_PATH=(Join-Path $model 'calibration.json')
    MODEL_VERSION='sales30-mvitv2s-personal-v3-bodycrop-curated-head-epoch36'; INPUT_FRAMING='trim-bodycrop-v1'
    CONFIDENCE_THRESHOLD='0.40'; MARGIN_THRESHOLD='0.0'; LEAD_THRESHOLD='0.15'; LABELS_VERIFIED='true'
    ALLOWED_ORIGINS=$originMatch.Groups[1].Value
    CLOUDFLARE_TURN_KEY_FILE=(Join-Path $ResourceRoot 'data\cloudflare-turn.json')
    INFERENCE_TOKEN_SECRET_FILE=(Join-Path $ResourceRoot 'data\inference-token-secret')
    MODAL_GPU_POLICY_FILE=$policy
    DISPLAY_ICE_SERVERS='[{"urls":"stun:stun.l.google.com:19302"}]'
    OMP_NUM_THREADS='4'
}
$xml = New-Object Xml.XmlDocument
$service = $xml.CreateElement('service'); [void]$xml.AppendChild($service)
$entries = [ordered]@{
    id='VSignBackend'; name='VSign Backend'; description='Existing VSign full backend; starts without user logon.'
    executable=$python; arguments='-m uvicorn app.main:app --host 127.0.0.1 --port 8000 --ws-max-size 6291456'
    workingdirectory=$repoRoot; startmode='Automatic'; logpath=$logs; stoptimeout='30 sec'; resetfailure='1 day'
}
foreach ($entry in $entries.GetEnumerator()) {
    $node = $xml.CreateElement($entry.Key); $node.InnerText = $entry.Value; [void]$service.AppendChild($node)
}
foreach ($entry in $environment.GetEnumerator()) {
    $node=$xml.CreateElement('env'); $node.SetAttribute('name',$entry.Key); $node.SetAttribute('value',$entry.Value)
    [void]$service.AppendChild($node)
}
$log=$xml.CreateElement('log'); $log.SetAttribute('mode','roll-by-size'); [void]$service.AppendChild($log)
foreach ($entry in @{sizeThreshold='10240';keepFiles='5'}.GetEnumerator()) {
    $node=$xml.CreateElement($entry.Key);$node.InnerText=$entry.Value;[void]$log.AppendChild($node)
}
foreach ($delay in @('5 sec','5 sec','30 sec')) {
    $node=$xml.CreateElement('onfailure');$node.SetAttribute('action','restart');$node.SetAttribute('delay',$delay)
    [void]$service.AppendChild($node)
}
$extensions=$xml.CreateElement('extensions');[void]$service.AppendChild($extensions)
$extension=$xml.CreateElement('extension');$extension.SetAttribute('enabled','true')
$extension.SetAttribute('className','WinSW.Plugins.RunawayProcessKillerExtension')
$extension.SetAttribute('id','killOnStartup');[void]$extensions.AppendChild($extension)
foreach ($entry in @{pidfile=(Join-Path $RuntimeRoot 'backend-child.pid');stopTimeout='5000';stopParentFirst='true'}.GetEnumerator()) {
    $node=$xml.CreateElement($entry.Key);$node.InnerText=$entry.Value;[void]$extension.AppendChild($node)
}
$xml.Save((Join-Path $bin 'VSignBackend.xml'))
& $wrapper install
if ($LASTEXITCODE -ne 0) { throw 'Backend service installation failed.' }
$tunnelToken = Join-Path $ResourceRoot 'data\cloudflare-tunnel-token'
$tunnelCommand = '"' + $cloudflared + '" --no-autoupdate --log-directory "' + $logs + '" --loglevel info tunnel --protocol http2 --metrics 127.0.0.1:20241 run --token-file "' + $tunnelToken + '"'
# Register the complete command before starting, so the installer never starts an unconfigured connector.
if (-not [Diagnostics.EventLog]::SourceExists('Cloudflared')) {
    New-EventLog -LogName Application -Source Cloudflared
}
New-Service -Name cloudflared -BinaryPathName $tunnelCommand -StartupType Automatic -DisplayName 'Cloudflared agent' -Description 'Existing VSign Cloudflare tunnel; file-based token and HTTP/2.' | Out-Null
foreach ($name in @('VSignBackend','cloudflared')) {
    Set-Service $name -StartupType Automatic
    & sc.exe failure $name reset= 86400 actions= restart/5000/restart/5000/restart/30000 | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "Could not set service recovery: $name" }
    & sc.exe failureflag $name 1 | Out-Null
}
# Preserve the existing Cloudflare route (127.0.0.1:8080) while standardizing uvicorn on 8000.
Set-Service iphlpsvc -StartupType Automatic
Start-Service iphlpsvc
& netsh.exe interface portproxy add v4tov4 listenaddress=127.0.0.1 listenport=8080 connectaddress=127.0.0.1 connectport=8000 protocol=tcp
if ($LASTEXITCODE -ne 0) { throw 'Could not preserve the existing local tunnel origin.' }
& powercfg.exe /change standby-timeout-ac 0
& powercfg.exe /change hibernate-timeout-ac 0
& powercfg.exe /setacvalueindex SCHEME_CURRENT SUB_BUTTONS LIDACTION 0
& powercfg.exe /setactive SCHEME_CURRENT
Set-ItemProperty -LiteralPath 'HKLM:\SYSTEM\CurrentControlSet\Control\Session Manager\Power' -Name HiberbootEnabled -Type DWord -Value 0
$updateKey='HKLM:\SOFTWARE\Microsoft\WindowsUpdate\UX\Settings'
New-Item -Path $updateKey -Force | Out-Null
New-ItemProperty -Path $updateKey -Name ActiveHoursStart -Value $ActiveHoursStart -PropertyType DWord -Force | Out-Null
New-ItemProperty -Path $updateKey -Name ActiveHoursEnd -Value $ActiveHoursEnd -PropertyType DWord -Force | Out-Null
New-ItemProperty -Path $updateKey -Name SmartActiveHoursState -Value 0 -PropertyType DWord -Force | Out-Null
$watchdog = Join-Path $RuntimeRoot 'watchdog.py'
Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'watchdog.py') -Destination $watchdog -Force
$action = New-ScheduledTaskAction -Execute $python -Argument ('"' + $watchdog + '" "' + $RuntimeRoot + '"')
$repeat = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 1)
$repeat.Repetition.StopAtDurationEnd = $false
$triggers = @((New-ScheduledTaskTrigger -AtStartup), $repeat)
$principal = New-ScheduledTaskPrincipal -UserId SYSTEM -LogonType ServiceAccount -RunLevel Highest
$settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Seconds 90) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
Register-ScheduledTask -TaskName 'VSign-HealthWatchdog' -Action $action -Trigger $triggers -Principal $principal -Settings $settings -Force | Out-Null
& wevtutil.exe sl Microsoft-Windows-TaskScheduler/Operational /e:true /ms:16777216
$probeAction = New-ScheduledTaskAction -Execute $python -Argument ('"' + (Join-Path $PSScriptRoot 'boot_probe.py') + '" "' + $RuntimeRoot + '"') -WorkingDirectory $repoRoot
$probeSettings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Minutes 5) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
Register-ScheduledTask -TaskName 'VSign-StartupProbe' -Action $probeAction -Trigger (New-ScheduledTaskTrigger -AtStartup) -Principal $principal -Settings $probeSettings -Force | Out-Null
Start-Service VSignBackend
Start-Service cloudflared
Write-Output "Services installed as LocalSystem. Backup: $backup"
Write-Output "Logs: $logs; Modal policy: $policy (off)"
