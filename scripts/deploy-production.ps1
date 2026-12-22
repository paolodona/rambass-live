# Deploy https://live.rambass.com (docs/deploy-live.md).
# Usage: scripts/deploy-production.ps1 [-SkipTests] [-GateOnly]
#
# 1. Refuses uncommitted or unpushed code: the server builds what is on origin/main.
# 2. Runs the gate (ruff, pytest in 4 parallel shards, the web tests) unless -SkipTests.
#    -GateOnly runs just that and deploys nothing.
# 3. Over SSH: git pull, build the image, restart the stack. The volume with the songs is never
#    touched: no `down -v`, no `volume rm`, no `system prune` (the server is shared).
# 4. Waits until the site's health check reports the deployed commit.
param([switch]$SkipTests, [switch]$GateOnly)

$ErrorActionPreference = "Stop"
$healthUrl = "https://live.rambass.com/api/v1/health"
$verifyTimeoutSec = 240
$shards = 4

# The one test the gate leaves out, by name. Every other failure stops the deploy.
$deselect = "tests/test_ezrender.py::test_the_plugin_renders_audible_drums_headlessly"
$deselectWhy = "it needs a licensed EZdrummer on this PC (the trial has run out); the site never uses it"

Set-Location (Join-Path $PSScriptRoot "..")

function Stop-Deploy([string]$why) {
    Write-Host $why -ForegroundColor Red
    exit 1
}

function Test-Gate {
    $python = ".venv/Scripts/python.exe"
    if (-not (Test-Path $python)) { Stop-Deploy "No .venv here: set the project up first." }
    Write-Host "=== Gate ===" -ForegroundColor Cyan
    & $python -m ruff check .
    if ($LASTEXITCODE -ne 0) { Stop-Deploy "Lint failed: not deploying." }

    Write-Host "Left out: $deselect" -ForegroundColor Yellow
    Write-Host "  because $deselectWhy" -ForegroundColor Yellow

    # Biggest file first onto the lightest shard. A new test file is picked up by itself.
    $groups = @(1..$shards | ForEach-Object { [pscustomobject]@{ Size = 0; Files = @() } })
    $files = Get-ChildItem tests -Recurse -Filter "test_*.py" | Sort-Object Length -Descending
    foreach ($file in $files) {
        $lightest = $groups | Sort-Object Size | Select-Object -First 1
        $lightest.Size += $file.Length
        $lightest.Files += (Resolve-Path -Relative $file.FullName)
    }
    $logs = Join-Path ([IO.Path]::GetTempPath()) "rambass-gate-$PID"
    New-Item -ItemType Directory -Force $logs | Out-Null
    $running = @()
    for ($i = 0; $i -lt $shards; $i++) {
        # Sorted, so the files of one folder stay together: pytest 9 loses a folder's conftest
        # fixtures when its files are given in between another folder's.
        $arguments = @("-m", "pytest", "-q", "-p", "no:cacheprovider", "--deselect", $deselect) +
            @($groups[$i].Files | Sort-Object)
        $process = Start-Process $python -ArgumentList $arguments -NoNewWindow -PassThru `
            -RedirectStandardOutput "$logs/$i.log" -RedirectStandardError "$logs/$i.err"
        $null = $process.Handle  # without this PowerShell 5.1 forgets the exit code
        $running += $process
    }
    $failed = $false
    for ($i = 0; $i -lt $shards; $i++) {
        $running[$i].WaitForExit()
        $summary = Get-Content "$logs/$i.log" -Tail 1
        if ($running[$i].ExitCode -eq 0) {
            Write-Host "  shard $($i + 1): $summary" -ForegroundColor Green
        } else {
            $failed = $true
            Write-Host "  shard $($i + 1) FAILED:" -ForegroundColor Red
            Get-Content "$logs/$i.log" -Tail 60 | ForEach-Object { Write-Host "    $_" }
            Get-Content "$logs/$i.err" -Tail 20 | ForEach-Object { Write-Host "    $_" }
        }
    }
    Remove-Item -Recurse -Force $logs -Confirm:$false
    if ($failed) { Stop-Deploy "Tests failed: not deploying." }

    if (Get-Command node -ErrorAction SilentlyContinue) {
        $webTests = @(Get-ChildItem web/tests -Filter "*.test.*js" -ErrorAction SilentlyContinue |
            ForEach-Object { Resolve-Path -Relative $_.FullName })
        if ($webTests.Count) {
            node --test --test-reporter=dot @webTests
            if ($LASTEXITCODE -ne 0) { Stop-Deploy "Web tests failed: not deploying." }
        }
    } else {
        Write-Host "  web tests NOT run: node is not installed here" -ForegroundColor Yellow
    }
    Write-Host "Gate passed." -ForegroundColor Green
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
        Write-Host "Deployed $expectedRef to live.rambass.com." -ForegroundColor Green
        exit 0
    }
    Start-Sleep -Seconds 5
}
$seen = if ($last) { $last.git_ref } else { "no answer" }
Write-Host "Expected $expectedRef, got: $seen. The stack was restarted; look at its log:" -ForegroundColor Red
Write-Host "  cd ~/live-production && docker compose -f docker-compose.deploy.yml logs --tail 100"
exit 1
