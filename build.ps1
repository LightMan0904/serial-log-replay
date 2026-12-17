$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot

$py = $env:VLOG_PYTHON
if (-not $py) { $py = 'python' }

if (Test-Path 'dist') { Remove-Item 'dist' -Recurse -Force }
if (Test-Path 'build') { Remove-Item 'build' -Recurse -Force }

# PyInstaller writes progress to stderr; do not let PowerShell treat it as fatal.
$ErrorActionPreference = 'Continue'
& $py -m PyInstaller --noconfirm --clean app.spec 2>&1 | Tee-Object -FilePath 'build.log' | Select-Object -Last 20
$code = $LASTEXITCODE
$ErrorActionPreference = 'Stop'
if ($code -ne 0) { throw "PyInstaller failed: $code (see build.log)" }

Copy-Item (Join-Path $PSScriptRoot 'README.md') (Join-Path $PSScriptRoot 'dist\VehicleLogLens\README.md') -Force
Copy-Item (Join-Path $PSScriptRoot 'CHANGELOG.md') (Join-Path $PSScriptRoot 'dist\VehicleLogLens\CHANGELOG.md') -Force
Copy-Item (Join-Path $PSScriptRoot 'LICENSE') (Join-Path $PSScriptRoot 'dist\VehicleLogLens\LICENSE') -Force
Copy-Item (Join-Path $PSScriptRoot 'VERSION') (Join-Path $PSScriptRoot 'dist\VehicleLogLens\VERSION') -Force

$zip = Join-Path $PSScriptRoot 'dist\VehicleLogLens.zip'
if (Test-Path $zip) { Remove-Item $zip -Force }
$srcDir = Join-Path $PSScriptRoot 'dist\VehicleLogLens'
Add-Type -AssemblyName System.IO.Compression.FileSystem
[System.IO.Compression.ZipFile]::CreateFromDirectory(
    $srcDir, $zip,
    [System.IO.Compression.CompressionLevel]::Optimal,
    $false
)
if (-not (Test-Path $zip)) { throw "zip not created: $zip" }

$size = [math]::Round((Get-Item $zip).Length / 1MB, 1)
Write-Host "built: $zip ($size MB)"
