$ErrorActionPreference = "Stop"

$repoRoot = if ($PSScriptRoot) {
    Split-Path -Parent $PSScriptRoot
} else {
    (Get-Location).Path
}
$rootInstaller = Join-Path $repoRoot "install.ps1"
if (-not (Test-Path $rootInstaller)) {
    throw "Terse root installer not found: $rootInstaller"
}
& $rootInstaller @args
