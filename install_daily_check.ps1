# One-time setup: registers a Windows scheduled task that runs check_openings.py every day at 09:00.
# If the PC is off or asleep at 09:00 it runs as soon as it is back on (and online).
# Runs as you, only while you are logged on (needed for the notification), with no console window.
#
# Run:     powershell -NoProfile -ExecutionPolicy Bypass -File install_daily_check.ps1
# Remove:  schtasks /Delete /TN "PhD Openings Daily Check" /F

$dir = Split-Path -Parent $MyInvocation.MyCommand.Path
$pythonw = 'C:\ProgramData\Miniconda3\pythonw.exe'
if (-not (Test-Path $pythonw)) { Write-Error "pythonw.exe not found at $pythonw"; exit 1 }

$action   = New-ScheduledTaskAction -Execute $pythonw -Argument ('"' + (Join-Path $dir 'check_openings.py') + '"') -WorkingDirectory $dir
$trigger  = New-ScheduledTaskTrigger -Daily -At 9:00am
$settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -RunOnlyIfNetworkAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Minutes 15)

Register-ScheduledTask -TaskName 'PhD Openings Daily Check' -Action $action -Trigger $trigger -Settings $settings -Force `
  -Description 'Checks Nordic university vacancy lists for PhD openings in multispectral/spectral imaging; writes site\openings.js and shows a notification for new matches.' | Out-Null

Get-ScheduledTask -TaskName 'PhD Openings Daily Check' | Get-ScheduledTaskInfo | Select-Object TaskName, NextRunTime
Write-Host 'Installed. Next run shown above. Results: http://localhost:5210/#openings (start.bat) or site\index.html#openings'
