# What runs on this computer, and how hard it works. Changes nothing.
# Looks twice, -Seconds apart, so a program that only wakes up now and then is seen too.
# ASCII only: Windows PowerShell 5.1 reads it as the local code page.
param(
    [Parameter(Mandatory = $true)][string]$Out,
    [int]$Seconds = 15
)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'

function Look {
    $all = @{}
    foreach ($p in Get-CimInstance Win32_Process) { $all["$($p.ProcessId) $($p.CreationDate.Ticks)"] = $p }
    return $all
}
$first = Look
$clock = [Diagnostics.Stopwatch]::StartNew()
# Time the drivers take. What they take, no program can use, and sound is the first to miss it.
$dpc = New-Object System.Collections.ArrayList
while ($clock.Elapsed.TotalSeconds -lt $Seconds) {
    Start-Sleep -Milliseconds 900
    try {
        $c = Get-CimInstance Win32_PerfFormattedData_PerfOS_Processor
        # One driver works on one core: the busiest core says more than all of them together.
        $worst = @($c | Where-Object { $_.Name -ne '_Total' } | ForEach-Object { [double]$_.PercentDPCTime + [double]$_.PercentInterruptTime } | Sort-Object)[-1]
        [void]$dpc.Add([double]$worst)
    } catch { }
}
$second = Look
$took = $clock.Elapsed.TotalSeconds
$cores = [Environment]::ProcessorCount

$services = @{}
foreach ($s in Get-CimInstance Win32_Service -Filter "State='Running'") {
    $k = "$($s.ProcessId)"
    if (-not $services.ContainsKey($k)) { $services[$k] = New-Object System.Collections.ArrayList }
    [void]$services[$k].Add("$($s.DisplayName)")
}
$windows = @{}
foreach ($p in Get-Process) { if ($p.MainWindowHandle -ne 0) { $windows["$($p.Id)"] = "$($p.MainWindowTitle)" } }

# This check itself, and what it was started by.
$mine = @{ "$PID" = $true }
$up = @($second.Values | Where-Object { $_.ProcessId -eq $PID })[0]
foreach ($p in $second.Values) { if ($p.ParentProcessId -eq $PID) { $mine["$($p.ProcessId)"] = $true } }

$list = New-Object System.Collections.ArrayList
foreach ($key in $second.Keys) {
    $p = $second[$key]
    if ($p.ProcessId -le 4 -or $mine.ContainsKey("$($p.ProcessId)")) { continue }
    $was = $first[$key]
    $cpu = [double]$p.KernelModeTime + [double]$p.UserModeTime
    $io = [double]$p.ReadTransferCount + [double]$p.WriteTransferCount
    if ($was) { $cpu -= [double]$was.KernelModeTime + [double]$was.UserModeTime; $io -= [double]$was.ReadTransferCount + [double]$was.WriteTransferCount }
    $company = ''; $about = ''
    if ($p.ExecutablePath) { try { $v = [Diagnostics.FileVersionInfo]::GetVersionInfo($p.ExecutablePath); $company = "$($v.CompanyName)".Trim(); $about = "$($v.FileDescription)".Trim() } catch { } }
    $k = "$($p.ProcessId)"
    [void]$list.Add([ordered]@{
        pid = [int]$p.ProcessId; name = "$($p.Name)"; path = "$($p.ExecutablePath)"; company = $company; about = $about
        window = $windows.ContainsKey($k); services = @($services[$k] | Where-Object { $_ })
        cpu = [Math]::Round($cpu / 1e7 / $took / $cores * 100, 2); disk = [Math]::Round($io / $took / 1e6, 2); memory = [Math]::Round([double]$p.WorkingSetSize / 1e6)
    })
}
$scanners = @()
try { $scanners = @(Get-CimInstance -Namespace root/SecurityCenter2 -ClassName AntiVirusProduct | ForEach-Object { "$($_.displayName)" } | Select-Object -Unique) } catch { }
$sorted = @($dpc | Sort-Object)
$answer = [ordered]@{
    seconds = [Math]::Round($took, 1); processes = @($list); scanners = $scanners; windows = "$env:SystemRoot"
    drivers = $(if ($sorted.Count) { $sorted[[int][Math]::Floor(($sorted.Count - 1) * 0.5)] } else { $null })
}
[IO.File]::WriteAllText($Out, (ConvertTo-Json -InputObject $answer -Depth 5))
