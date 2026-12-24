[CmdletBinding()]
param(
    [switch]$Demo,
    [ValidateRange(1,65535)][int]$Port = 8765,
    [ValidatePattern('^([01][0-9]|2[0-3]):[0-5][0-9]$')][string]$Time = '06:00',
    [string]$DataDirectory
)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root '.venv/Scripts/python.exe'
if (-not (Test-Path -LiteralPath $python)) { throw 'Run ./scripts/Install.ps1 first.' }
$mode = if ($Demo) { 'demo' } else { 'serve' }
$options = @('-m','core',$mode,'--time',$Time,'--port',"$Port")
if ($DataDirectory) { $options += @('--data',$ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($DataDirectory)) }
Push-Location -LiteralPath $root
try {
    Write-Output "Dashboard http://127.0.0.1:$Port/vms/"
    & $python @options
    if ($LASTEXITCODE -ne 0) { throw 'Dashboard stopped with an error.' }
} finally {
    Pop-Location
}
