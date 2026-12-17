# Register the local research ledger. No brokerage account is used.
[CmdletBinding()]
param([Parameter(Mandatory)][string]$PythonPath,
      [Parameter(Mandatory)][ValidatePattern('^[0-9]{4}-[0-9]{2}-[0-9]{2}$')][string]$FirstDay)
$ErrorActionPreference = 'Stop'
$name = 'Autovest-Paper-Light'
if ([TimeZoneInfo]::Local.Id -ne 'Tokyo Standard Time') { throw 'Japan local time required' }
$dir = Join-Path $env:LOCALAPPDATA 'Autovest\jquants-light'
$entry = Join-Path $PSScriptRoot 'paper_daily.py'
foreach ($file in $PythonPath,$entry,(Join-Path $dir 'connection.dpapi'),(Join-Path $dir 'start-date.txt')) {
    if (-not (Test-Path -LiteralPath $file -PathType Leaf)) { throw 'Complete Light setup first' }
}
$source = Join-Path $env:LOCALAPPDATA 'Autovest\paper-runtime'
if ($PSScriptRoot -ne $source) { throw 'Install the checked build in the private runtime directory first' }
if ([IO.Path]::GetFileName($PythonPath) -ne 'pythonw.exe') { throw 'Use pythonw.exe' }
[void][datetime]::ParseExact($FirstDay,'yyyy-MM-dd',[Globalization.CultureInfo]::InvariantCulture)
$user = [Security.Principal.WindowsIdentity]::GetCurrent().Name
$times = @('01:10','07:40','17:10','20:45')
$triggers = foreach ($at in $times) {
    New-ScheduledTaskTrigger -Daily -At ([datetime]::Today.Add([timespan]::ParseExact($at,'hh\:mm',[Globalization.CultureInfo]::InvariantCulture)))
}
$triggers += New-ScheduledTaskTrigger -AtLogOn -User $user
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -StartWhenAvailable -ExecutionTimeLimit (New-TimeSpan -Minutes 60) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
$arguments = '-E -s -B -X utf8 "' + $entry + '" --start ' + $FirstDay + ' --run'
$action = New-ScheduledTaskAction -Execute $PythonPath -Argument $arguments -WorkingDirectory $PSScriptRoot
$existing = Get-ScheduledTask -TaskPath '\' | Where-Object { $_.TaskName -eq $name }
if (-not $existing) {
    Register-ScheduledTask -TaskName $name -TaskPath '\' -Principal $principal -Action $action -Settings $settings -Trigger $triggers -Description 'AUTOVEST paper ledger. 11 ChatGPT requests per market date at most. No trading.' | Out-Null
}
$task = Get-ScheduledTask -TaskName $name -TaskPath '\'
if ($task.State -eq 'Disabled' -or $task.Actions.Count -ne 1 -or
    $task.Actions[0].Execute -ne $PythonPath -or $task.Actions[0].Arguments -cne $arguments -or
    $task.Actions[0].WorkingDirectory -ne $PSScriptRoot -or $task.Principal.LogonType -ne 'Interactive' -or
    $task.Principal.RunLevel -ne 'Limited' -or -not $task.Settings.StartWhenAvailable -or
    $task.Triggers.Count -ne 5 -or $task.Settings.MultipleInstances -ne 'IgnoreNew') { throw 'Task mismatch' }
foreach ($at in $times) {
    if (-not ($task.Triggers | Where-Object { $_.DaysInterval -eq 1 -and $_.Enabled -and
        ([datetime]$_.StartBoundary).ToString('HH:mm') -eq $at })) { throw 'Daily trigger mismatch' }
}
if (-not ($task.Triggers | Where-Object { $_.CimClass.CimClassName -eq 'MSFT_TaskLogonTrigger' -and $_.Enabled })) {
    throw 'Missing logon trigger'
}
Write-Output "Verified $name"
