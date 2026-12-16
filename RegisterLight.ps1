# Install only after the local Light setup and explicit approval by the current user.
[CmdletBinding()]
param([Parameter(Mandatory)][string]$PythonPath)
$ErrorActionPreference = 'Stop'
$name = 'Autovest-JQuants-Light'
if ([TimeZoneInfo]::Local.Id -ne 'Tokyo Standard Time') { throw 'Japan local time required' }
$dir = Join-Path $env:LOCALAPPDATA 'Autovest\jquants-light'
$entry = Join-Path $PSScriptRoot 'light_schedule.py'
foreach ($file in $PythonPath,$entry,(Join-Path $dir 'connection.dpapi'),(Join-Path $dir 'start-date.txt')) {
    if (-not (Test-Path -LiteralPath $file -PathType Leaf)) { throw 'Complete Light setup first' }
}
$user = [Security.Principal.WindowsIdentity]::GetCurrent().Name
$times = @('00:45','07:15','16:45','18:15','20:15')
$triggers = foreach ($at in $times) {
    New-ScheduledTaskTrigger -Daily -At ([datetime]::Today.Add([timespan]::ParseExact($at,'hh\:mm',[Globalization.CultureInfo]::InvariantCulture)))
}
$triggers += New-ScheduledTaskTrigger -AtLogOn -User $user
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Minutes 60) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -RestartCount 2 -RestartInterval (New-TimeSpan -Minutes 15)
$arguments = '-E -s -B -X utf8 "' + $entry + '" --run'
$action = New-ScheduledTaskAction -Execute $PythonPath -Argument $arguments -WorkingDirectory $PSScriptRoot
$existing = Get-ScheduledTask -TaskPath '\' | Where-Object { $_.TaskName -eq $name }
if (-not $existing) {
    Register-ScheduledTask -TaskName $name -TaskPath '\' -Principal $principal -Action $action -Settings $settings -Trigger $triggers -Description 'AUTOVEST J-Quants research data only. No brokerage or orders.' | Out-Null
}
$task = Get-ScheduledTask -TaskName $name -TaskPath '\'
if ($task.State -eq 'Disabled' -or $task.Actions.Count -ne 1 -or
    $task.Actions[0].Execute -ne $PythonPath -or $task.Actions[0].Arguments -cne $arguments -or
    $task.Actions[0].WorkingDirectory -ne $PSScriptRoot -or $task.Principal.LogonType -ne 'Interactive' -or
    $task.Principal.RunLevel -ne 'Limited' -or -not $task.Settings.StartWhenAvailable -or
    $task.Triggers.Count -ne 6 -or $task.Settings.MultipleInstances -ne 'IgnoreNew') { throw 'Task mismatch' }
foreach ($at in $times) {
    if (-not ($task.Triggers | Where-Object { $_.DaysInterval -eq 1 -and $_.Enabled -and
        ([datetime]$_.StartBoundary).ToString('HH:mm') -eq $at })) { throw 'Daily trigger mismatch' }
}
if (-not ($task.Triggers | Where-Object { $_.CimClass.CimClassName -eq 'MSFT_TaskLogonTrigger' -and $_.Enabled })) {
    throw 'Missing logon trigger'
}
Write-Output "Verified $name"
