# Registers the user-level scheduled tasks that keep GE500 running on Windows.
# No admin rights required. Re-running replaces the existing tasks.
#
#   GE500 Collector:      every hour at :07 (source finalisation delay), plus at
#                         logon, with catch-up if the machine was asleep or off.
#   GE500 Daily Publish:  analytics derive + publish run, once a day at the local
#                         equivalent of 02:35 UTC (the previous UTC day's /24h
#                         window is collected by the 01:07 UTC run).
#
# The tasks run only while this user is logged in (non-admin S4U registration is
# unreliable); missed hours are healed automatically by the 72h gap-heal window.
$ErrorActionPreference = "Stop"
$project = Split-Path -Parent $PSScriptRoot

$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable `
    -DontStopIfGoingOnBatteries -AllowStartIfOnBatteries `
    -ExecutionTimeLimit (New-TimeSpan -Minutes 55) `
    -MultipleInstances IgnoreNew

$collect = New-ScheduledTaskAction -Execute "powershell.exe" `
    -Argument "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$project\scripts\run_collect.ps1`""
$hourly = New-ScheduledTaskTrigger -Once -At ((Get-Date).Date.AddMinutes(7)) `
    -RepetitionInterval (New-TimeSpan -Hours 1)
$logon = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
Register-ScheduledTask -TaskName "GE500 Collector" -Action $collect `
    -Trigger $hourly, $logon -Settings $settings -Force | Out-Null

$publish = New-ScheduledTaskAction -Execute "powershell.exe" `
    -Argument "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$project\scripts\run_daily.ps1`""
$publishAt = [DateTime]::UtcNow.Date.AddHours(2).AddMinutes(35).ToLocalTime()
$daily = New-ScheduledTaskTrigger -Daily -At $publishAt
Register-ScheduledTask -TaskName "GE500 Daily Publish" -Action $publish `
    -Trigger $daily -Settings $settings -Force | Out-Null

Write-Output "Registered 'GE500 Collector' (hourly at :07 + at logon, catch-up enabled)."
Write-Output ("Registered 'GE500 Daily Publish' (daily at {0:HH:mm} local)." -f $publishAt)
Write-Output "Verify with: Get-ScheduledTask -TaskName 'GE500*'"
