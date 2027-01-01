# Deploy https://live.rambass.com (docs/deploy-live.md).
# Usage: scripts/deploy-production.ps1 [-SkipTests] [-GateOnly]
#
# 1. Refuses uncommitted or unpushed code: the server builds what is on origin/main.
# 2. Runs the gate (scripts/gate.sh: ruff, pytest, the web tests) unless -SkipTests.
#    -GateOnly runs just that and deploys nothing.
# 3. Over SSH: git pull, build the image, restart the stack. The volume with the songs is never
#    touched: no `down -v`, no `volume rm`, no `system prune` (the server is shared).
# 4. Waits until the site's health check reports the deployed commit.
param([switch]$SkipTests, [switch]$GateOnly)

$ErrorActionPreference = "Stop"
$healthUrl = "https://live.rambass.com/api/v1/health"
$verifyTimeoutSec = 240

Set-Location (Join-Path $PSScriptRoot "..")

function Stop-Deploy([string]$why) {
    Write-Host $why -ForegroundColor Red
    exit 1
}

function Test-Gate {
    & "$PSScriptRoot/run-gate.ps1"
    if ($LASTEXITCODE -ne 0) { Stop-Deploy "Gate failed: not deploying." }
}

if ($GateOnly) { Test-Gate; exit 0 }

git fetch -q origin main
if ($LASTEXITCODE -ne 0) { Stop-Deploy "Cannot reach GitHub." }
if ((git rev-parse --abbrev-ref HEAD) -ne "main") { Stop-Deploy "Not on main." }
# songs/ and setlists/ never enter the image, so edits there cannot change what is deployed.
$dirty = git status --porcelain -- . ":(exclude)songs" ":(exclude)setlists"
if ($dirty) { $dirty | ForEach-Object { Write-Host "  $_" }; Stop-Deploy "Uncommitted changes: commit and push first." }
$ahead = git rev-list --count origin/main..HEAD
if ($ahead -ne "0") { Stop-Deploy "$ahead commit(s) not pushed: git push first." }
$behind = git rev-list --count HEAD..origin/main
if ($behind -ne "0") { Stop-Deploy "origin/main has $behind newer commit(s): git pull first." }
# A fixed length, so the PC and the server shorten it the same way.
$expectedRef = git rev-parse --short=12 HEAD

if (-not $SkipTests) { Test-Gate }

. "$PSScriptRoot/op-auth.ps1"

Write-Host "=== Deploying $expectedRef to live.rambass.com ===" -ForegroundColor Cyan
$compose = "docker compose -f docker-compose.deploy.yml"
$script = "set -e; cd ~/live-production; git pull --ff-only origin main; " +
    "export GIT_REF=`$(git rev-parse --short=12 HEAD); test `$GIT_REF = $expectedRef; " +
    "$compose build; $compose up -d; docker image prune -f"
# git and docker write progress to stderr, which PowerShell 5.1 turns into errors under "Stop".
# Only the exit code decides. -T: a tty hangs on Windows.
$ErrorActionPreference = "Continue"
& $ssh -T -n -o StrictHostKeyChecking=accept-new "$user@$host_" $script
$sshExit = $LASTEXITCODE
$ErrorActionPreference = "Stop"
if ($sshExit -ne 0) { Stop-Deploy "Deploy failed (exit code $sshExit)." }

Write-Host "Waiting for $healthUrl to report $expectedRef..." -ForegroundColor Cyan
$deadline = (Get-Date).AddSeconds($verifyTimeoutSec)
$last = $null
while ((Get-Date) -lt $deadline) {
    try { $last = Invoke-RestMethod -Uri $healthUrl -TimeoutSec 10 } catch { $last = $null }
    if ($last -and $last.git_ref -eq $expectedRef) {
        @($last.problems) | Where-Object { $_ } | ForEach-Object { Write-Host "  $_" -ForegroundColor Yellow }
        if ($last.ok -ne $true) { Stop-Deploy "Deployed $expectedRef, but the site is not healthy." }
        Write-Host "Deployed $expectedRef to live.rambass.com." -ForegroundColor Green        exit 0
    }
    Start-Sleep -Seconds 5
}
$seen = if ($last) { $last.git_ref } else { "no answer" }
Write-Host "Expected $expectedRef, got: $seen. The stack was restarted; look at its log:" -ForegroundColor Red
Write-Host "  cd ~/live-production && docker compose -f docker-compose.deploy.yml logs --tail 100"
exit 1
