# Registers the "Rundown Audio" task: reads aloud every summary that has no audio yet, in every voice of
# wl\voice.json (scripts\speak.py --all --apply). Runs at logon and daily, and carries on where it stopped; a
# whole library takes days the first time. No Claude usage. Needs .venv-tts (INSTALL.md). Log: wl\speak.log.
# Remove it with: .\uninstall-tasks.ps1 -TaskName 'Rundown Audio'
param([string]$TaskName = 'Rundown Audio')
$ErrorActionPreference = 'Stop'

$repo = Split-Path (Split-Path $PSScriptRoot)
$parts = @((Join-Path $PSScriptRoot 'hidden_run.vbs'), (Join-Path $repo '.venv-tts\Scripts\pythonw.exe'),
    (Join-Path $repo 'scripts\speak.py'), '--all', '--apply')
$action = New-ScheduledTaskAction -Execute 'wscript.exe' `
    -Argument ('//B //Nologo ' + (($parts | ForEach-Object { "`"$_`"" }) -join ' '))
$daily = New-ScheduledTaskTrigger -Daily -At '6:00 AM'
# Local time without a zone: with the UTC time it gets by default, the task shifts at each clock change.
$daily.StartBoundary = (Get-Date).Date.AddHours(6).ToString('s')
$logon = New-ScheduledTaskTrigger -AtLogOn -User "$env:USERDOMAIN\$env:USERNAME"
# No time limit: the first run is days long.
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable `
    -MultipleInstances IgnoreNew -ExecutionTimeLimit ([TimeSpan]::Zero)
Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $daily, $logon -Settings $settings -Force | Out-Null
Write-Host "Registered task: $TaskName (at logon and daily, 6:00 AM). Start it now: Start-ScheduledTask '$TaskName'"
