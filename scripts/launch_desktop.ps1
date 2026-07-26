param(
    [switch]$CheckOnly
)

$ErrorActionPreference = "Stop"
$projectRoot = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $projectRoot

$candidates = @(
    @{ Name = "project virtual environment"; Exe = Join-Path $projectRoot ".venv\Scripts\python.exe"; Prefix = @() },
    @{
        Name = "Codex bundled document runtime"
        Exe = Join-Path $env:USERPROFILE ".cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
        Prefix = @()
    }
)

$py = Get-Command py -ErrorAction SilentlyContinue
if ($py) {
    $candidates += @{ Name = "Python 3.12 launcher"; Exe = $py.Source; Prefix = @("-3.12") }
}
$python = Get-Command python -ErrorAction SilentlyContinue
if ($python) {
    $candidates += @{ Name = "system Python"; Exe = $python.Source; Prefix = @() }
}

$selected = $null
foreach ($candidate in $candidates) {
    if (-not (Test-Path -LiteralPath $candidate.Exe)) {
        continue
    }
    & $candidate.Exe @($candidate.Prefix) -c "import docx, pypdf, tkinter, webview" 2>$null
    if ($LASTEXITCODE -eq 0) {
        $selected = $candidate
        break
    }
}

if (-not $selected) {
    Write-Host "T-T Agent could not find Python with python-docx, pypdf, tkinter, and pywebview." -ForegroundColor Red
    Write-Host "Create .venv in this project and run: python -m pip install -e ."
    exit 1
}

Write-Host "T-T Agent runtime: $($selected.Name) [$($selected.Exe)]"
if ($CheckOnly) {
    exit 0
}

& $selected.Exe @($selected.Prefix) -m tt_agent workspace
exit $LASTEXITCODE
