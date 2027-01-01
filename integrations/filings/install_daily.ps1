$ErrorActionPreference = 'Stop'
$name = 'TunaFarm-FilingsDaily'
$shell = (Get-Command powershell.exe -CommandType Application).Source
$script = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot 'daily.ps1')).Path
$root = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..\..')).Path
$arguments = '-NoLogo -NoProfile -NonInteractive -WindowStyle Hidden -File "' + $script + '"'
$identity = [Security.Principal.WindowsIdentity]::GetCurrent()
$kst = [TimeZoneInfo]::FindSystemTimeZoneById('Korea Standard Time')
$now = [TimeZoneInfo]::ConvertTimeFromUtc([DateTime]::UtcNow, $kst)
$next = $now.Date.AddHours(9).AddMinutes(40)
if ($next -le $now) { $next = $next.AddDays(1) }

$task = Get-ScheduledTask -TaskPath '\' -TaskName $name -ErrorAction SilentlyContinue
if (-not $task) {
    $action = New-ScheduledTaskAction -Execute $shell -Argument $arguments -WorkingDirectory $root
    $trigger = New-ScheduledTaskTrigger -Daily -At $next
    # Anchor the trigger to KST even when the workstation changes time zones.
    $trigger.StartBoundary = [TimeZoneInfo]::ConvertTimeToUtc($next, $kst).ToString('s') + 'Z'
    $principal = New-ScheduledTaskPrincipal -UserId $identity.Name -LogonType Interactive -RunLevel Limited
    $settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Hours 20)
    $description = 'Tuna Farm public filings refresh, daily at 09:40 KST during user sessions.'
    Register-ScheduledTask -TaskPath '\' -TaskName $name -Action $action -Trigger $trigger -Settings $settings -Principal $principal -Description $description | Out-Null
    $task = Get-ScheduledTask -TaskPath '\' -TaskName $name
}

$info = Get-ScheduledTaskInfo -TaskPath '\' -TaskName $name
$nextKst = [TimeZoneInfo]::ConvertTime($info.NextRunTime, $kst)
if ($task.Actions.Count -ne 1 -or $task.Actions[0].Execute -ne $shell -or
    $task.Actions[0].Arguments -ne $arguments -or $task.Actions[0].WorkingDirectory -ne $root -or
    $task.Principal.UserId -notin @($identity.Name, $identity.User.Value, $env:USERNAME) -or
    $task.Principal.LogonType -ne 'Interactive' -or $task.Principal.RunLevel -ne 'Limited' -or
    $task.Triggers.Count -ne 1 -or $task.Triggers[0].DaysInterval -ne 1 -or
    -not $task.Triggers[0].Enabled -or -not $task.Settings.Enabled -or
    $nextKst.TimeOfDay -ne $next.TimeOfDay -or -not $task.Settings.StartWhenAvailable -or
    $task.Settings.MultipleInstances -ne 'IgnoreNew') {
    throw "Task $name does not match this installation. No existing task was overwritten."
}
[pscustomobject]@{
    TaskName = $name
    State = $task.State
    NextRunKST = $nextKst.ToString('yyyy-MM-dd HH:mm:ss')
    StartWhenAvailable = $task.Settings.StartWhenAvailable
    MultipleInstances = $task.Settings.MultipleInstances
    LogonType = $task.Principal.LogonType
}
