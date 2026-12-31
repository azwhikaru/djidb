param(
    [string]$TaskName = "DJIDB-Firmware-Sync",
    [int]$IntervalHours = 6,
    [int]$Workers = 16
)

$ErrorActionPreference = "Stop"

if ($IntervalHours -lt 1) {
    throw "IntervalHours must be >= 1"
}

$ScriptPath = Join-Path $PSScriptRoot "run_scheduled.ps1"
$ActionArgs = "-NoProfile -ExecutionPolicy Bypass -File `"$ScriptPath`" -Workers $Workers"
$Action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument $ActionArgs
$Trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(2) `
    -RepetitionInterval (New-TimeSpan -Hours $IntervalHours)
$Settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries

Register-ScheduledTask `
    -TaskName $TaskName `
    -Action $Action `
    -Trigger $Trigger `
    -Settings $Settings `
    -Description "Incremental DJI firmware archive sync and static site build" `
    -Force | Out-Null

Write-Output "Registered scheduled task '$TaskName' running every $IntervalHours hour(s)."
Write-Output "Script: $ScriptPath"
