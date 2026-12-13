# Windows PowerShell
$ErrorActionPreference = 'Stop'
Write-Host 'Setting up MTDrive for Windows'
$uv = Get-Command uv.exe -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
if ($uv) {
    $uvPath = $uv.Source
} else {
    $installDir = if ($env:UV_INSTALL_DIR) { $env:UV_INSTALL_DIR } else { Join-Path $HOME '.local\bin' }
    $uvPath = Join-Path $installDir 'uv.exe'
    if (!(Test-Path -LiteralPath $uvPath)) {
        $env:UV_INSTALL_DIR = $installDir
        powershell.exe -NoProfile -ExecutionPolicy Bypass -Command "Invoke-RestMethod 'https://astral.sh/uv/install.ps1' | Invoke-Expression"
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    }
}
& $uvPath tool install --reinstall-package mtdrive --python 3.12 "${PSScriptRoot}[tui]"
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
$binDir = & $uvPath tool dir --bin
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
& (Join-Path $binDir 'mtdrive.exe') configure
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
& $uvPath tool update-shell
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
Write-Host 'Open a new terminal and run: mtdrive -i'
