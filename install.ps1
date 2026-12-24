param(
    [string]$TerseHome = "",
    [string]$TerseRepo = "https://github.com/lightphos/terse.git",
    [string]$TerseRef = "main",
    [switch]$SkipTls,
    [switch]$Force
)

$ErrorActionPreference = "Stop"

if (-not $TerseHome) {
    $TerseHome = if ($env:TERSE_HOME) { $env:TERSE_HOME } else { Join-Path $env:USERPROFILE ".terse" }
}
$TerseHome = [Environment]::ExpandEnvironmentVariables($TerseHome)
$binDir = Join-Path $TerseHome "bin"
$compilerDir = Join-Path $TerseHome "compiler"
$libDir = Join-Path $TerseHome "lib"
$outDir = Join-Path $TerseHome "out"

Write-Host "Terse install -> $TerseHome"

$sourceDir = $null
$scriptRoot = if ($PSScriptRoot) { $PSScriptRoot } else { (Get-Location).Path }
if (Test-Path (Join-Path $scriptRoot "compiler\tersec.py")) {
    $sourceDir = $scriptRoot
    Write-Host "Using local tree: $sourceDir"
} elseif (Test-Path (Join-Path (Get-Location) "compiler\tersec.py")) {
    $sourceDir = (Get-Location).Path
    Write-Host "Using cwd tree: $sourceDir"
}

if (-not $sourceDir) {
    $tempDir = Join-Path ([System.IO.Path]::GetTempPath()) ("terse-" + [guid]::NewGuid().ToString("N"))
    New-Item -ItemType Directory -Path $tempDir -Force | Out-Null
    try {
        $git = Get-Command git -ErrorAction SilentlyContinue
        if ($git) {
            Write-Host "Cloning $TerseRepo ($TerseRef)"
            & git clone --depth 1 --branch $TerseRef $TerseRepo $tempDir
            if ($LASTEXITCODE -ne 0) { throw "git clone failed" }
            $sourceDir = $tempDir
        } else {
            $archive = Join-Path ([System.IO.Path]::GetTempPath()) ("terse-" + [guid]::NewGuid().ToString("N") + ".zip")
            $url = "$TerseRepo".TrimEnd(".git") + "/archive/refs/heads/$TerseRef.zip"
            Write-Host "Downloading $url"
            Invoke-WebRequest -Uri $url -OutFile $archive
            Expand-Archive -LiteralPath $archive -DestinationPath $tempDir -Force
            Remove-Item -LiteralPath $archive -Force
            $sourceDir = Get-ChildItem -LiteralPath $tempDir -Directory | Select-Object -First 1 -ExpandProperty FullName
        }
    } catch {
        throw "Could not obtain Terse source: $($_.Exception.Message)"
    }
}

$python = $null
$pythonArgs = @()
$pythonCommand = $null
foreach ($candidate in @("py -3.12", "py -3", "python", "python3")) {
    $parts = $candidate.Split(" ")
    $command = Get-Command $parts[0] -ErrorAction SilentlyContinue
    if ($command) {
        $probeArgs = if ($parts.Count -gt 1) { @($parts[1], "-c", "import sys; raise SystemExit(0 if sys.version_info >= (3, 12) else 1)") } else { @("-c", "import sys; raise SystemExit(0 if sys.version_info >= (3, 12) else 1)") }
        & $command.Source @probeArgs *> $null
        if ($LASTEXITCODE -eq 0) {
            $python = $command.Source
            $pythonArgs = if ($parts.Count -gt 1) { @($parts[1]) } else { @() }
            $pythonCommand = (($pythonArgs | ForEach-Object { '"' + $_ + '"' }) -join " ")
            break
        }
    }
}
if (-not $python) {
    throw "Python 3.12+ is required. Install it and ensure py/python is on PATH."
}

$cCompiler = $null
foreach ($name in @("gcc", "clang", "cc")) {
    $command = Get-Command $name -ErrorAction SilentlyContinue
    if ($command) { $cCompiler = $command.Source; break }
}
if (-not $cCompiler) {
    Write-Warning "No C compiler found. Install MSYS2 UCRT64 GCC: pacman -S mingw-w64-ucrt-x86_64-gcc"
}

New-Item -ItemType Directory -Path $compilerDir, $binDir, $libDir, $outDir -Force | Out-Null
Copy-Item -LiteralPath (Join-Path $sourceDir "compiler") -Destination $TerseHome -Recurse -Force
if (Test-Path (Join-Path $sourceDir "lib")) {
    Copy-Item -LiteralPath (Join-Path $sourceDir "lib") -Destination $TerseHome -Recurse -Force
}

$tcCmd = Join-Path $binDir "tc.cmd"
$tcPs1 = Join-Path $binDir "tc.ps1"
$tcCmdContent = @"
@echo off
set "TERSE_HOME=$TerseHome"
set "TERSE_LIB=$libDir"
set "PYTHONPATH=$compilerDir;%PYTHONPATH%"
"@ + "`r`n`"$python`" $pythonCommand `"$compilerDir\tersec.py`" %*"
$tersecCmdContent = $tcCmdContent.Replace("tc.cmd", "tersec.cmd")

Set-Content -LiteralPath $tcCmd -Value $tcCmdContent -Encoding ascii
Set-Content -LiteralPath (Join-Path $binDir "tersec.cmd") -Value $tersecCmdContent -Encoding ascii

$pythonInvocation = "'" + $python.Replace("'", "''") + "'"
foreach ($argument in $pythonArgs) {
    $pythonInvocation += " '" + $argument.Replace("'", "''") + "'"
}
$escapedTerseHome = $TerseHome.Replace("'", "''")
$escapedLibDir = $libDir.Replace("'", "''")
$escapedCompilerDir = $compilerDir.Replace("'", "''")
$psContent = @"
`$env:TERSE_HOME = '$escapedTerseHome'
`$env:TERSE_LIB = '$escapedLibDir'
`$env:PYTHONPATH = '$escapedCompilerDir' + `$(if (`$env:PYTHONPATH) { ';' + `$env:PYTHONPATH } else { '' })
& $pythonInvocation '$escapedCompilerDir\tersec.py' @args
if (`$LASTEXITCODE -ne 0) { return `$LASTEXITCODE }
"@
Set-Content -LiteralPath $tcPs1 -Value $psContent -Encoding utf8
Set-Content -LiteralPath (Join-Path $binDir "tersec.ps1") -Value $psContent -Encoding utf8

$launcher = Join-Path $sourceDir "lib\tooling\win\te.exe"
if (-not (Test-Path $launcher)) { throw "Windows te launcher not found: $launcher" }
Copy-Item -LiteralPath $launcher -Destination (Join-Path $binDir "te.exe") -Force

$userPath = [Environment]::GetEnvironmentVariable("Path", "User")
$pathEntries = @($userPath -split ";" | Where-Object { $_ })
if ($pathEntries -notcontains $binDir) {
    [Environment]::SetEnvironmentVariable("Path", (($binDir + ";" + $userPath).Trim(";")), "User")
    $env:Path = $binDir + ";" + $env:Path
    Write-Host "Added $binDir to the user PATH"
} else {
    Write-Host "PATH already configured: $binDir"
}

$helpResult = & $python @pythonArgs $compilerDir\tersec.py --help 2>&1
if ($LASTEXITCODE -ne 0) {
    throw "Installed compiler smoke check failed: $helpResult"
}

Write-Host ""
Write-Host "Installed:"
Write-Host "  compiler $compilerDir"
Write-Host "  libs     $libDir"
Write-Host "  commands $binDir\tc.cmd, $binDir\tersec.cmd, $binDir\te.exe"
Write-Host ""
Write-Host "Open a new terminal, then run:"
Write-Host "  tc build app.te -o `$env:USERPROFILE\.terse\out\app"
if (-not $SkipTls) {
    Write-Host "HTTPS needs the MSYS2 UCRT64 OpenSSL package:"
    Write-Host "  pacman -S mingw-w64-ucrt-x86_64-openssl"
}
