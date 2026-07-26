param(
    [string]$PythonExecutable = "",
    [switch]$Clean
)

$ErrorActionPreference = "Stop"
$projectRoot = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $projectRoot

if ([string]::IsNullOrWhiteSpace($PythonExecutable)) {
    $bundled = Join-Path $env:USERPROFILE ".cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
    if (Test-Path -LiteralPath $bundled) {
        $PythonExecutable = $bundled
    } else {
        $command = Get-Command python -ErrorAction SilentlyContinue
        if ($command) { $PythonExecutable = $command.Source }
    }
}
if (-not $PythonExecutable -or -not (Test-Path -LiteralPath $PythonExecutable)) {
    throw "Python 3.11+ was not found. Use -PythonExecutable to provide it."
}

$buildTools = Join-Path $projectRoot ".build-tools"
$oldPythonPath = $env:PYTHONPATH
$env:PYTHONPATH = "$buildTools;$projectRoot"
try {
    & $PythonExecutable -c "import PyInstaller" 2>$null
    if ($LASTEXITCODE -ne 0) {
        throw "PyInstaller is missing. Install it into .build-tools before building."
    }

    $releaseRoot = Join-Path $projectRoot "release"
    $portableDir = Join-Path $releaseRoot "T-T-Agent"
    $archivePath = Join-Path $releaseRoot "T-T-Agent-Windows-x64.zip"
    $checksumPath = Join-Path $releaseRoot "SHA256SUMS.txt"
    $verificationPath = Join-Path $releaseRoot "T-T-Agent-Windows-x64.verification.json"
    $workDir = Join-Path $projectRoot "tmp\pyinstaller"
    $specDir = Join-Path $projectRoot "tmp\pyinstaller-spec"
    $verificationRoot = Join-Path $projectRoot "tmp\release-verification"
    foreach ($path in @($portableDir, $archivePath, $checksumPath, $verificationPath, $workDir, $specDir, $verificationRoot)) {
        $full = [System.IO.Path]::GetFullPath($path)
        if (-not $full.StartsWith($projectRoot, [System.StringComparison]::OrdinalIgnoreCase)) {
            throw "Refusing cleanup outside the workspace: $full"
        }
        if ($Clean -and (Test-Path -LiteralPath $full)) {
            Remove-Item -LiteralPath $full -Recurse -Force
        }
    }
    if (Test-Path -LiteralPath $portableDir) {
        throw "Portable output already exists: $portableDir. Use -Clean to rebuild."
    }

    & $PythonExecutable -m PyInstaller `
        --noconfirm `
        --clean `
        --onedir `
        --windowed `
        --name "T-T-Agent" `
        --distpath $releaseRoot `
        --workpath $workDir `
        --specpath $specDir `
        --paths $projectRoot `
        --copy-metadata python-docx `
        --copy-metadata pypdf `
        --copy-metadata pywebview `
        --collect-all webview `
        --collect-data tt_agent `
        --exclude-module PIL `
        --exclude-module numpy `
        (Join-Path $projectRoot "scripts\portable_entry.py")
    if ($LASTEXITCODE -ne 0) {
        throw "PyInstaller failed with exit code $LASTEXITCODE"
    }

    Copy-Item -LiteralPath (Join-Path $projectRoot "packaging\start-portable.cmd") -Destination (Join-Path $portableDir "Start-T-T-Agent.cmd")
    Copy-Item -LiteralPath (Join-Path $projectRoot "packaging\PORTABLE-README.txt") -Destination (Join-Path $portableDir "README.txt")
    $doctorReport = Join-Path $portableDir "doctor-build.json"
    $doctorArguments = "--doctor-report `"$doctorReport`""
    $doctorProcess = Start-Process `
        -FilePath (Join-Path $portableDir "T-T-Agent.exe") `
        -ArgumentList $doctorArguments `
        -PassThru `
        -Wait `
        -WindowStyle Hidden
    if ($doctorProcess.ExitCode -ne 0) {
        throw "Portable doctor failed with exit code $($doctorProcess.ExitCode)"
    }
    if (-not (Test-Path -LiteralPath $doctorReport)) {
        throw "Portable doctor did not create its report"
    }
    $doctor = Get-Content -LiteralPath $doctorReport -Raw -Encoding UTF8 | ConvertFrom-Json
    if (-not $doctor.passed) { throw "Portable doctor reported a required failure" }

    $catalogReport = Join-Path $portableDir "catalog-build.json"
    $catalogArguments = "--catalog-report `"$catalogReport`""
    $catalogProcess = Start-Process `
        -FilePath (Join-Path $portableDir "T-T-Agent.exe") `
        -ArgumentList $catalogArguments `
        -PassThru `
        -Wait `
        -WindowStyle Hidden
    if ($catalogProcess.ExitCode -ne 0) {
        throw "Portable template catalog check failed with exit code $($catalogProcess.ExitCode)"
    }
    if (-not (Test-Path -LiteralPath $catalogReport)) {
        throw "Portable template catalog check did not create its report"
    }
    $catalog = Get-Content -LiteralPath $catalogReport -Raw -Encoding UTF8 | ConvertFrom-Json
    $tqe = $catalog.templates | Where-Object { $_.id -eq "ieee-tqe-v4" }
    if (-not $catalog.passed -or -not $tqe -or $tqe.coverage -ne "partial" -or -not $tqe.rule_pack_valid) {
        throw "Portable template catalog is missing the verified IEEE TQE partial rules"
    }

    $capabilitiesReport = Join-Path $portableDir "capabilities-build.json"
    $capabilitiesArguments = "--capabilities-report `"$capabilitiesReport`""
    $capabilitiesProcess = Start-Process `
        -FilePath (Join-Path $portableDir "T-T-Agent.exe") `
        -ArgumentList $capabilitiesArguments `
        -PassThru `
        -Wait `
        -WindowStyle Hidden
    if ($capabilitiesProcess.ExitCode -ne 0) {
        throw "Portable capabilities check failed with exit code $($capabilitiesProcess.ExitCode)"
    }
    if (-not (Test-Path -LiteralPath $capabilitiesReport)) {
        throw "Portable capabilities check did not create its report"
    }
    $capabilities = Get-Content -LiteralPath $capabilitiesReport -Raw -Encoding UTF8 | ConvertFrom-Json
    $failedCapabilities = @($capabilities.checks.PSObject.Properties | Where-Object { -not [bool]$_.Value })
    if (-not $capabilities.passed -or $failedCapabilities.Count -gt 0) {
        throw "Portable capabilities report contains a required failure"
    }

    Compress-Archive `
        -LiteralPath $portableDir `
        -DestinationPath $archivePath `
        -CompressionLevel Optimal

    New-Item -ItemType Directory -Path $verificationRoot -Force | Out-Null
    Expand-Archive -LiteralPath $archivePath -DestinationPath $verificationRoot
    $extractedPortableDir = Join-Path $verificationRoot "T-T-Agent"
    $extractedExecutable = Join-Path $extractedPortableDir "T-T-Agent.exe"
    if (-not (Test-Path -LiteralPath $extractedExecutable)) {
        throw "Extracted archive is missing T-T-Agent.exe"
    }
    $sourceExeHash = (Get-FileHash -LiteralPath (Join-Path $portableDir "T-T-Agent.exe") -Algorithm SHA256).Hash
    $extractedExeHash = (Get-FileHash -LiteralPath $extractedExecutable -Algorithm SHA256).Hash
    if ($sourceExeHash -ne $extractedExeHash) {
        throw "Extracted executable hash does not match the packaged executable"
    }

    $verificationReports = Join-Path $verificationRoot "verification-reports"
    New-Item -ItemType Directory -Path $verificationReports -Force | Out-Null
    $extractedDoctorPath = Join-Path $verificationReports "doctor.json"
    $extractedDoctorProcess = Start-Process `
        -FilePath $extractedExecutable `
        -ArgumentList "--doctor-report `"$extractedDoctorPath`"" `
        -PassThru `
        -Wait `
        -WindowStyle Hidden
    if ($extractedDoctorProcess.ExitCode -ne 0 -or -not (Test-Path -LiteralPath $extractedDoctorPath)) {
        throw "Extracted portable doctor failed"
    }
    $extractedDoctor = Get-Content -LiteralPath $extractedDoctorPath -Raw -Encoding UTF8 | ConvertFrom-Json
    if (-not $extractedDoctor.passed) { throw "Extracted portable doctor reported a required failure" }

    $extractedCatalogPath = Join-Path $verificationReports "catalog.json"
    $extractedCatalogProcess = Start-Process `
        -FilePath $extractedExecutable `
        -ArgumentList "--catalog-report `"$extractedCatalogPath`"" `
        -PassThru `
        -Wait `
        -WindowStyle Hidden
    if ($extractedCatalogProcess.ExitCode -ne 0 -or -not (Test-Path -LiteralPath $extractedCatalogPath)) {
        throw "Extracted portable template catalog check failed"
    }
    $extractedCatalog = Get-Content -LiteralPath $extractedCatalogPath -Raw -Encoding UTF8 | ConvertFrom-Json
    $extractedTqe = $extractedCatalog.templates | Where-Object { $_.id -eq "ieee-tqe-v4" }
    if (-not $extractedCatalog.passed -or -not $extractedTqe -or -not $extractedTqe.rule_pack_valid) {
        throw "Extracted portable template catalog is invalid"
    }

    $extractedCapabilitiesPath = Join-Path $verificationReports "capabilities.json"
    $extractedCapabilitiesProcess = Start-Process `
        -FilePath $extractedExecutable `
        -ArgumentList "--capabilities-report `"$extractedCapabilitiesPath`"" `
        -PassThru `
        -Wait `
        -WindowStyle Hidden
    if ($extractedCapabilitiesProcess.ExitCode -ne 0 -or -not (Test-Path -LiteralPath $extractedCapabilitiesPath)) {
        throw "Extracted portable capabilities check failed"
    }
    $extractedCapabilities = Get-Content -LiteralPath $extractedCapabilitiesPath -Raw -Encoding UTF8 | ConvertFrom-Json
    $failedExtractedCapabilities = @($extractedCapabilities.checks.PSObject.Properties | Where-Object { -not [bool]$_.Value })
    if (-not $extractedCapabilities.passed -or $failedExtractedCapabilities.Count -gt 0) {
        throw "Extracted portable capabilities report contains a required failure"
    }

    $archiveHash = (Get-FileHash -LiteralPath $archivePath -Algorithm SHA256).Hash
    Set-Content `
        -LiteralPath $checksumPath `
        -Value "$archiveHash  T-T-Agent-Windows-x64.zip" `
        -Encoding ascii
    $verification = [ordered]@{
        schema_version = "1.0"
        passed = $true
        verified_at = [DateTime]::UtcNow.ToString("o")
        archive = "T-T-Agent-Windows-x64.zip"
        archive_sha256 = $archiveHash
        archive_size = (Get-Item -LiteralPath $archivePath).Length
        source_executable_sha256 = $sourceExeHash
        extracted_executable_sha256 = $extractedExeHash
        frozen_doctor = [bool]$extractedDoctor.passed
        template_catalog = [bool]$extractedCatalog.passed
        conversation_capabilities = [bool]$extractedCapabilities.passed
    }
    $verificationJson = ($verification | ConvertTo-Json -Depth 5) + "`n"
    [System.IO.File]::WriteAllText(
        $verificationPath,
        $verificationJson,
        (New-Object System.Text.UTF8Encoding($false))
    )
    Remove-Item -LiteralPath $verificationRoot -Recurse -Force

    Write-Host "T-T Agent portable build: $portableDir"
    Write-Host "Doctor report: $doctorReport"
    Write-Host "Template catalog report: $catalogReport"
    Write-Host "Portable archive: $archivePath"
    Write-Host "Archive verification: $verificationPath"
    Write-Host "SHA-256: $archiveHash"
}
finally {
    $env:PYTHONPATH = $oldPythonPath
}
