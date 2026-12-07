# Creates (or updates) the Windows scheduled task "GovJob Alert daily check":
# runs scripts/run-daily-check.ps1 every day at 08:00, and as soon as possible if the PC was off at 08:00.
# Runs only while you are logged in, so no password is stored. Remove it with:
#   Unregister-ScheduledTask -TaskName "GovJob Alert daily check" -Confirm:$false
param([string]$At = "08:00")

$script = Join-Path $PSScriptRoot "run-daily-check.ps1"
$action = New-ScheduledTaskAction -Execute "powershell.exe" `
    -Argument "-NoProfile -NonInteractive -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$script`""
$trigger = New-ScheduledTaskTrigger -Daily -At $At
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit (New-TimeSpan -Hours 1) -MultipleInstances IgnoreNew
Register-ScheduledTask -TaskName "GovJob Alert daily check" -Action $action -Trigger $trigger -Settings $settings `
    -Description "GovJob Alert: daily source check from this PC (Indian IP). GitHub Actions is the backup." -Force |
    Select-Object TaskName, State
