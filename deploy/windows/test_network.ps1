#Requires -RunAsAdministrator
param(
    [Parameter(Mandatory=$true)][string]$AdapterName,
    [string]$RuntimeRoot = 'C:\ProgramData\VSign',
    [switch]$RestoreOnly
)
$ErrorActionPreference = 'Stop'
$log = Join-Path $RuntimeRoot 'logs\network-recovery-test.log'
function Record([string]$Message) { [IO.File]::AppendAllText($log, "$(Get-Date -Format o) $Message`r`n") }
if ($RestoreOnly) {
    Enable-NetAdapter -Name $AdapterName -Confirm:$false
    Record 'Restore task enabled the adapter.'
    exit 0
}
$adapter=Get-NetAdapter -Name $AdapterName -ErrorAction Stop
if ($adapter.Status -ne 'Up') { throw 'The selected adapter must be connected before this test.' }
try {
    Record 'Beginning planned 60-second network interruption.'
    Disable-NetAdapter -Name $AdapterName -Confirm:$false
    Start-Sleep -Seconds 60
} finally {
    Enable-NetAdapter -Name $AdapterName -Confirm:$false
    Record 'Adapter re-enabled after planned interruption.'
}
