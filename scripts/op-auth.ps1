# Where to deploy, for the deploy scripts. Dot-source this file: . "$PSScriptRoot/op-auth.ps1"
#
# Sets $host_, $user and $ssh. If scripts/deploy.local (git-ignored, lines `host=...` and
# `user=...`) exists they come from there; otherwise from the 1Password item the other sites on
# this server use ($env:LIVE_OP_ITEM names another one).
# Throws on failure (a plain `exit` in a dot-sourced file does not stop the caller).

# Windows' own OpenSSH, which talks to the Windows key agent. Started from Git Bash, plain `ssh`
# would be Git's copy, which does not.
$ssh = Join-Path $env:SystemRoot "System32\OpenSSH\ssh.exe"
if (-not (Test-Path $ssh)) { $ssh = (Get-Command ssh -ErrorAction Stop).Source }

$localFile = Join-Path $PSScriptRoot "deploy.local"
if (Test-Path $localFile) {
    $values = @{}
    foreach ($line in Get-Content $localFile) {
        if ($line -match '^\s*(host|user)\s*=\s*(\S+)\s*$') { $values[$Matches[1]] = $Matches[2] }
    }
    if (-not ($values.host -and $values.user)) { throw "scripts/deploy.local needs host=... and user=... lines" }
    $host_ = $values.host
    $user = $values.user
    Write-Host "Deploy target from scripts/deploy.local (1Password skipped)" -ForegroundColor Green
    return
}

$env:OP_ACCOUNT = "my.1password.com"
$opItem = if ($env:LIVE_OP_ITEM) { $env:LIVE_OP_ITEM } else { "whatevernote deploy" }

# Read directly: op read prompts for sign-in if needed. Don't call `op whoami` first: redirecting
# its output breaks the 1Password desktop-app pipe on Windows, and the next op read fails.
$ErrorActionPreference = "Continue"
$host_ = op read "op://Private/$opItem/host" 2>$null
$opReadOk = $LASTEXITCODE -eq 0
$ErrorActionPreference = "Stop"

if (-not $opReadOk) {
    Write-Host "1Password not signed in, signing in..." -ForegroundColor Yellow
    op signin
    if ($LASTEXITCODE -ne 0) {
        Write-Host "1Password sign-in failed. Is the desktop app running, with" -ForegroundColor Red
        Write-Host "Settings > Developer > 'Connect with 1Password CLI' on?" -ForegroundColor Red
        throw "1Password sign-in failed"
    }
    $host_ = op read "op://Private/$opItem/host"
    if ($LASTEXITCODE -ne 0) { throw "1Password: cannot read the host from '$opItem'" }
}
$user = op read "op://Private/$opItem/user"
if ($LASTEXITCODE -ne 0) { throw "1Password: cannot read the user from '$opItem'" }
Write-Host "1Password: authenticated ($opItem)" -ForegroundColor Green
