[CmdletBinding(SupportsShouldProcess)]
param(
    [ValidatePattern('^([01][0-9]|2[0-3]):[0-5][0-9]$')][string]$Time = '06:00',
    [string]$DataDirectory
)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root '.venv/Scripts/pythonw.exe'
if (-not (Test-Path -LiteralPath $python)) { throw 'Run ./scripts/Install.ps1 first.' }
if (!$DataDirectory) { $DataDirectory = Join-Path $root 'data' }
$resolved = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($DataDirectory)
$user = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$taskName = "VendorModelScraper-$env:USERNAME"
$bangkok = [System.TimeZoneInfo]::FindSystemTimeZoneById('SE Asia Standard Time')
$thaiNow = [System.TimeZoneInfo]::ConvertTimeFromUtc([datetime]::UtcNow,$bangkok)
$thaiAt = [datetime]::SpecifyKind($thaiNow.Date.Add([timespan]::Parse($Time)),[DateTimeKind]::Unspecified)
$at = [System.TimeZoneInfo]::ConvertTimeToUtc($thaiAt,$bangkok).ToLocalTime()
if ($PSCmdlet.ShouldProcess($taskName, "Register daily task at $Time Asia/Bangkok and at logon")) {
    $action = New-ScheduledTaskAction -Execute $python -WorkingDirectory $root -Argument ('-m core daily --data "{0}" --time {1}' -f $resolved,$Time)
    $daily = New-ScheduledTaskTrigger -Daily -At $at
    $logon = New-ScheduledTaskTrigger -AtLogOn -User $user
    $settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -MultipleInstances IgnoreNew -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
    $principal = New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited
    Register-ScheduledTask -TaskName $taskName -Action $action -Trigger @($daily,$logon) -Settings $settings -Principal $principal
}
