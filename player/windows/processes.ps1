# What runs on this computer, and how hard it works. Changes nothing.
# Looks twice, -Seconds apart, so a program that only wakes up now and then is seen too.
# ASCII only: Windows PowerShell 5.1 reads it as the local code page.
param(
    [Parameter(Mandatory = $true)][string]$Out,
    [int]$Seconds = 15,
    [string]$Shows = ''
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
$paging = New-Object System.Collections.ArrayList
$disk = New-Object System.Collections.ArrayList
$speed = New-Object System.Collections.ArrayList
while ($clock.Elapsed.TotalSeconds -lt $Seconds) {
    Start-Sleep -Milliseconds 1800     # asking costs something too
    try {
        $c = Get-CimInstance Win32_PerfFormattedData_PerfOS_Processor
        # One driver works on one core: the busiest core says more than all of them together.
        $worst = @($c | Where-Object { $_.Name -ne '_Total' } | ForEach-Object { [double]$_.PercentDPCTime + [double]$_.PercentInterruptTime } | Sort-Object)[-1]
        [void]$dpc.Add([double]$worst)
    } catch { }
    try { [void]$paging.Add([double](Get-CimInstance Win32_PerfFormattedData_PerfOS_Memory).PagesInputPersec) } catch { }
    try { [void]$disk.Add([double](Get-CimInstance Win32_PerfFormattedData_PerfDisk_PhysicalDisk -Filter "Name='_Total'").PercentDiskTime) } catch { }
    try { [void]$speed.Add([double](Get-CimInstance Win32_PerfFormattedData_Counters_ProcessorInformation -Filter "Name='_Total'").PercentPerformanceLimit) } catch { }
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
# The one in the middle: a single spike says little, and this check makes some itself.
function Middle($List) { $s = @($List | Sort-Object); if ($s.Count) { return $s[[int][Math]::Floor(($s.Count - 1) * 0.5)] } return $null }
function Ask([scriptblock]$Block, $Otherwise) { try { return & $Block } catch { return $Otherwise } }

$os = Get-CimInstance Win32_OperatingSystem
$radios = @(Ask { Get-NetAdapter -Physical | Where-Object { $_.Status -eq 'Up' -or ($_.PhysicalMediaType -match '802.11|Wireless' -and $_.Status -ne 'Disabled' -and $_.Status -ne 'Not Present') } | Where-Object { $_.PhysicalMediaType -match '802.11|Wireless' } | ForEach-Object { "Wi-Fi ($($_.Name))" } })
$radios += @(Ask { Get-PnpDevice -Class Bluetooth -PresentOnly -Status OK -ErrorAction Stop | Where-Object { $_.InstanceId -match '^(USB|PCI|ACPI)' } | ForEach-Object { 'Bluetooth' } | Select-Object -First 1 })
$plane = Ask { (Get-Item -LiteralPath 'HKLM:\SYSTEM\CurrentControlSet\Control\RadioManagement\SystemRadioState').GetValue('') } $null
$letter = $(if ($Shows -match '^([A-Za-z]):') { $Matches[1] } else { 'C' })
$facts = [ordered]@{
    wireless = @($radios | Where-Object { $_ })
    airplane = $(if ($null -eq $plane) { $null } else { [int]$plane -eq 1 })
    bluetoothInput = [bool](Ask { @(Get-PnpDevice -Class Keyboard, Mouse -PresentOnly -Status OK -ErrorAction Stop | Where-Object { $_.InstanceId -match 'BTH' -or $_.InstanceId -match '\{00001124|\{00001812' }).Count -gt 0 } $false)
    freeMemory = [Math]::Round([double]$os.FreePhysicalMemory / 1000)
    paging = $(if ($null -eq (Middle $paging)) { 0 } else { Middle $paging })
    pageFile = Ask { [bool](Get-CimInstance Win32_ComputerSystem).AutomaticManagedPagefile -or @(Get-CimInstance Win32_PageFileUsage).Count -gt 0 } $null
    diskBusy = $(if ($null -eq (Middle $disk)) { 0 } else { Middle $disk })
    badDisks = @(Ask { Get-PhysicalDisk | Where-Object { "$($_.HealthStatus)" -in 'Warning', 'Unhealthy' } | ForEach-Object { "$($_.FriendlyName)" } } | Where-Object { $_ })
    spinning = [bool](Ask { "$((Get-Partition -DriveLetter $letter | Get-Disk | Get-PhysicalDisk).MediaType)" -eq 'HDD' } $false)
    throttled = Middle $speed
    fastStart = Ask { [int](Get-ItemProperty -LiteralPath 'HKLM:\SYSTEM\CurrentControlSet\Control\Session Manager\Power').HiberbootEnabled -eq 1 } $null
    days = [Math]::Round(((Get-Date) - $os.LastBootUpTime).TotalDays, 2)
    usbSleep = Ask { @(Get-CimInstance -Namespace root/wmi -ClassName MSPower_DeviceEnable -ErrorAction Stop | Where-Object { $_.Enable -and $_.InstanceName -match '^USB\\ROOT_HUB' }).Count } $null
    # 1235 is Focusrite. A device straight on the computer has a root hub as its parent.
    onHub = [bool](Ask { @(Get-PnpDevice -PresentOnly -ErrorAction Stop | Where-Object { $_.InstanceId -match '^USB\\VID_1235' -and $_.InstanceId -notmatch '&MI_' } | Where-Object { (Get-PnpDeviceProperty -InstanceId $_.InstanceId -KeyName 'DEVPKEY_Device_Parent').Data -notmatch 'ROOT_HUB' }).Count -gt 0 } $false)
    badDevices = @(Ask { Get-CimInstance Win32_PnPEntity -Filter 'ConfigManagerErrorCode <> 0' | Where-Object { $_.ConfigManagerErrorCode -notin 22, 45 } | ForEach-Object { "$($_.Name)" } } | Where-Object { $_ })
    background = (Ask { [int](Get-ItemProperty -LiteralPath 'HKLM:\SYSTEM\CurrentControlSet\Control\PriorityControl').Win32PrioritySeparation } 2) -eq 24
    startup = @(Ask { Get-CimInstance Win32_StartupCommand | Where-Object { $_.Name -notmatch 'SecurityHealth|Ramba' } | ForEach-Object { "$($_.Name)" } | Select-Object -Unique } | Where-Object { $_ })
}
$answer = [ordered]@{
    seconds = [Math]::Round($took, 1); processes = @($list); scanners = $scanners; windows = "$env:SystemRoot"
    drivers = Middle $dpc; facts = $facts
}
[IO.File]::WriteAllText($Out, (ConvertTo-Json -InputObject $answer -Depth 5))
