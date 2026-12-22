# Check everything a deploy needs. Usage: scripts/deploy-preflight.ps1
# Read-only: changes nothing anywhere.

$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")
Write-Host "=== live.rambass.com deploy pre-flight ===" -ForegroundColor Cyan

Write-Host "  [1/4] Deploy target"
. "$PSScriptRoot/op-auth.ps1"
# Exit codes are checked below. Under "Stop", Windows PowerShell 5.1 turns any stderr line of a
# native command (ssh's "Permanently added ...") into a terminating error.
$ErrorActionPreference = "Continue"
$sshArgs = @("-T", "-n", "-o", "ConnectTimeout=10", "-o", "BatchMode=yes",
             "-o", "StrictHostKeyChecking=accept-new", "$user@$host_")

Write-Host "  [2/4] SSH..." -NoNewline
$out = & $ssh @sshArgs "echo ok" 2>$null
if ($out -ne "ok") {
    Write-Host " FAILED: cannot sign in to the server" -ForegroundColor Red
    exit 1
}
Write-Host " OK" -ForegroundColor Green

Write-Host "  [3/4] Server set up..." -NoNewline
# Names what is missing, never a value. No double quotes: PowerShell 5.1 would eat them.
$check = @(
    'cd ~/live-production 2>/dev/null || { echo clone; exit; }'
    'test -d .git || echo clone'
    'test -d ~/live-backups || echo backups-folder'
    'docker network inspect proxy >/dev/null 2>&1 || echo proxy-network'
    'test -f .env || { echo .env; exit; }'
    'grep -qx COMPOSE_PROJECT_NAME=live-prod .env || echo COMPOSE_PROJECT_NAME'
    'grep -q ^LIVE_PUBLIC_URL=https:// .env || echo LIVE_PUBLIC_URL'
    'for k in LIVE_GOOGLE_CLIENT_ID LIVE_GOOGLE_CLIENT_SECRET LIVE_ALLOWED_EMAILS LIVE_ADMIN_EMAIL; do grep -q ^$k=. .env || echo later:$k; done'
    'test $(df --output=avail -k . | tail -1) -gt 3000000 || echo disk-space'
    'echo checked'
) -join "; "
$found = @(& $ssh @sshArgs $check 2>$null)
if ($found -notcontains "checked" -and $found -notcontains "clone" -and $found -notcontains ".env") {
    Write-Host " FAILED: the check did not run" -ForegroundColor Red
    exit 1
}
$later = @($found | Where-Object { $_ -like "later:*" } | ForEach-Object { $_.Substring(6) })
$missing = @($found | Where-Object { $_ -ne "checked" -and $_ -notlike "later:*" })
if ($missing.Count) {
    Write-Host " MISSING: $($missing -join ', ')" -ForegroundColor Red
    Write-Host "  See docs/deploy-live.md, 'One-time setup'." -ForegroundColor Yellow
    exit 1
}
Write-Host " OK" -ForegroundColor Green
if ($later.Count) {
    Write-Host "  Empty in .env, so nobody can sign in yet: $($later -join ', ')" -ForegroundColor Yellow
}

Write-Host "  [4/4] Git clean and pushed..." -NoNewline
git fetch -q origin main
$dirty = git status --porcelain -- . ":(exclude)songs" ":(exclude)setlists"
$ahead = git rev-list --count origin/main..HEAD
if ($dirty -or $ahead -ne "0") {
    Write-Host " NOT YET" -ForegroundColor Yellow
    if ($dirty) { Write-Host "  There are uncommitted changes" -ForegroundColor Yellow }
    if ($ahead -ne "0") { Write-Host "  $ahead commit(s) not pushed" -ForegroundColor Yellow }
} else {
    Write-Host " OK" -ForegroundColor Green
}
Write-Host "Pre-flight passed." -ForegroundColor Green
