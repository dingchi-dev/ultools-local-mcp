# Run from Windows PowerShell or PowerShell 7. Does not change global settings.
[CmdletBinding()]
param(
    [switch] $Dev,
    [string] $Python = "python"
)
$ErrorActionPreference = "Stop"
function Invoke-ULToolsPython {
    param([string] $Exe, [string[]] $Arguments)
    & $Exe @Arguments
    if ($LASTEXITCODE -ne 0) { throw "Python command failed ($LASTEXITCODE). See the output above." }
}
Push-Location -LiteralPath $PSScriptRoot
try {
    $venv = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $venv)) {
        Invoke-ULToolsPython $Python @("-m", "venv", ".venv")
    }
    Invoke-ULToolsPython $venv @("-c", "import sys; assert sys.platform == 'win32' and sys.version_info >= (3, 11), 'Use Windows Python 3.11 or later'")
    $project = if ($Dev) { ".[dev]" } else { "." }
    Invoke-ULToolsPython $venv @("-m", "pip", "install", "--disable-pip-version-check", "-c", "requirements.lock", "-e", $project)
    Invoke-ULToolsPython $venv @("-m", "pip", "check")
    Invoke-ULToolsPython $venv @("-c", "from ultools import runtime; p=runtime.load_policy(); assert p.config_status == 'loaded', p.config_status")
    Invoke-ULToolsPython $venv @("-m", "ultools", "--version")
    Write-Host "Ready. Run .\start.cmd or .\.venv\Scripts\python.exe -m ultools demo"
}
finally {
    Pop-Location
}
