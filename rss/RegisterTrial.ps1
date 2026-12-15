# Per-user scheduled task. No password, admin rights, or login automation.
[CmdletBinding()]
param(
    [Parameter(Mandatory)][ValidatePattern('^Autovest-\d{4}-\d{2}-\d{2}$')][string]$Name,
    [Parameter(Mandatory)][string]$PythonPath,
    [Parameter(Mandatory)][ValidatePattern('^[a-fA-F0-9]{64}$')][string]$PlanSha,
    [Parameter(Mandatory)][ValidatePattern('^[a-fA-F0-9]{64}$')][string]$CalendarSha,
    [Parameter(Mandatory)][string]$First,
    [Parameter(Mandatory)][string]$Last
)
$ErrorActionPreference = 'Stop'
if ([TimeZoneInfo]::Local.Id -ne 'Tokyo Standard Time') { throw 'Japan local time required' }
$start = [DateTime]::ParseExact($First,'yyyy-MM-dd',[Globalization.CultureInfo]::InvariantCulture)
$end = [DateTime]::ParseExact($Last,'yyyy-MM-dd',[Globalization.CultureInfo]::InvariantCulture)
if ($end -lt (Get-Date).Date -or $start -gt $end) { throw 'Trial has ended or dates are invalid' }
$triggers = foreach ($hour in 16,20) {
    $t = New-ScheduledTaskTrigger -Weekly -DaysOfWeek Monday,Tuesday,Wednesday,Thursday,Friday -At ($start.AddHours($hour).AddMinutes(30))
    $t.EndBoundary = $end.ToString('yyyy-MM-dd') + 'T23:59:00'
    $t
}
$user = [Security.Principal.WindowsIdentity]::GetCurrent().Name
$principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
$settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Minutes 15) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
$entry = Join-Path (Split-Path -Parent $PSScriptRoot) 'trial_schedule.py'
$Arguments = '-X utf8 -B "' + $entry + '" --run --plan-sha ' + $PlanSha + ' --calendar-sha ' + $CalendarSha
$action = New-ScheduledTaskAction -Execute $PythonPath -Argument $Arguments -WorkingDirectory (Split-Path -Parent $PSScriptRoot)
$existing = Get-ScheduledTask -TaskPath '\' | Where-Object { $_.TaskName -eq $Name }
if (-not $existing) {
    Register-ScheduledTask -TaskName $Name -TaskPath '\' -Principal $principal -Action $action -Settings $settings -Trigger $triggers -Description 'AUTOVEST daily price research only' | Out-Null
}
$task = Get-ScheduledTask -TaskPath '\' -TaskName $Name
if ($task.State -eq 'Disabled' -or $task.Actions.Count -ne 1 -or
    $task.Actions[0].Execute -ne $PythonPath -or $task.Actions[0].Arguments -cne $Arguments -or
    $task.Triggers.Count -ne 2 -or $task.Principal.LogonType -ne 'Interactive' -or
    $task.Principal.RunLevel -ne 'Limited') { throw 'Registered task does not match' }
foreach ($t in $triggers) {
    if (-not ($task.Triggers | Where-Object {
        ([datetime]$_.StartBoundary -eq [datetime]$t.StartBoundary) -and
        ([datetime]$_.EndBoundary -eq [datetime]$t.EndBoundary) -and
        ($_.DaysOfWeek -eq $t.DaysOfWeek)
    })) { throw 'Schedule mismatch' }
}
Write-Output "Verified $Name"
