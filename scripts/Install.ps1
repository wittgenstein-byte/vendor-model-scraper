[CmdletBinding()]
param([switch]$Development)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Push-Location -LiteralPath $root
try {
    if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
        throw 'Install uv, then run this script again.'
    }
    $options = @('sync', '--locked')
    if (-not $Development) { $options += '--no-dev' }
    & uv @options
    if ($LASTEXITCODE -ne 0) { throw 'uv sync failed' }
    Write-Output 'Installed. Run ./scripts/Start-Dashboard.ps1 or use -Demo for offline data.'
} finally {
    Pop-Location
}
