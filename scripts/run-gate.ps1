# Runs scripts/gate.sh, the same checks the Linux deploy runs, through Git Bash. Exit code is the gate's.
# Git's own bash, not the first `bash` on PATH: that is often WSL's, which cannot see the tools here.
Set-Location (Join-Path $PSScriptRoot "..")
$gitBash = Join-Path (Split-Path (Split-Path (Get-Command git).Source)) "bin\bash.exe"
if (-not (Test-Path $gitBash)) { Write-Host "Git Bash not found at $gitBash" -ForegroundColor Red; exit 1 }
$ErrorActionPreference = "Continue"
& $gitBash scripts/gate.sh @args
exit $LASTEXITCODE
