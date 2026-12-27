# Gig mode: keeps Windows quiet for a show, and puts everything back afterwards.
#
#   Check   says how things are. Changes nothing.
#   On      saves how each thing was, then changes it. Twice in a row is fine: what was saved the
#           first time stays.
#   Off     puts back what was saved.
#
# User: the settings of the person signed in. Machine: needs an administrator; the player asks with
# the usual Windows question. The answer is written to -Out as JSON: [{id, ok, detail}].
# ASCII only: Windows PowerShell 5.1 reads it as the local code page.
param(
    [Parameter(Mandatory = $true)][ValidateSet('Check', 'On', 'Off')][string]$Do,
    [Parameter(Mandatory = $true)][ValidateSet('User', 'Machine')][string]$Scope,
    [Parameter(Mandatory = $true)][string]$Out,
    [Parameter(Mandatory = $true)][string]$Saved,
    [string]$Shows = '',
    [switch]$KeepNetwork
)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$plan = 'a5b10000-9a1b-4a00-8e00-52616d626131'
$results = New-Object System.Collections.ArrayList
$before = @{}
if (Test-Path -LiteralPath $Saved) {
    (Get-Content -LiteralPath $Saved -Raw | ConvertFrom-Json).PSObject.Properties | ForEach-Object { $before[$_.Name] = $_.Value }
}

function Save-Before {
    $folder = Split-Path -Parent $Saved
    if (-not (Test-Path -LiteralPath $folder)) { New-Item -ItemType Directory -Force -Path $folder | Out-Null }
    if ($before.Count) {
        [IO.File]::WriteAllText("$Saved.new", ($before | ConvertTo-Json -Depth 6))
        Move-Item -LiteralPath "$Saved.new" -Destination $Saved -Force
    } elseif (Test-Path -LiteralPath $Saved) { Remove-Item -LiteralPath $Saved }
}
# What was there is on the disk before anything is changed.
function Remember([string]$Id, $Value) {
    if (-not $before.ContainsKey($Id)) { $before[$Id] = $Value; Save-Before }
}
function Forget([string]$Id) { $before.Remove($Id); Save-Before }
function Say([string]$Id, [bool]$Ok, [string]$Detail = '') {
    [void]$results.Add([ordered]@{ id = $Id; ok = $Ok; detail = $Detail })
}

# --- values in the registry: group, path, name, kind, value for the gig ---
$userValues = @(
    @('notifications', 'HKCU:\Software\Microsoft\Windows\CurrentVersion\PushNotifications', 'ToastEnabled', 'DWord', 0),
    @('notifications', 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Notifications\Settings', 'NOC_GLOBAL_SETTING_TOASTS_ENABLED', 'DWord', 0),
    @('notifications', 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Notifications\Settings', 'NOC_GLOBAL_SETTING_ALLOW_NOTIFICATION_SOUND', 'DWord', 0),
    @('popups', 'HKCU:\Software\Microsoft\Windows\CurrentVersion\UserProfileEngagement', 'ScoobeSystemSettingEnabled', 'DWord', 0),
    @('popups', 'HKCU:\Software\Microsoft\Windows\CurrentVersion\ContentDeliveryManager', 'SubscribedContent-310093Enabled', 'DWord', 0),
    @('popups', 'HKCU:\Software\Microsoft\Windows\CurrentVersion\ContentDeliveryManager', 'SubscribedContent-338389Enabled', 'DWord', 0),
    @('popups', 'HKCU:\Software\Microsoft\Windows\CurrentVersion\ContentDeliveryManager', 'SoftLandingEnabled', 'DWord', 0),
    @('popups', 'HKCU:\Software\Microsoft\Windows\Windows Error Reporting', 'DontShowUI', 'DWord', 1),
    @('popups', 'HKCU:\Software\Microsoft\GameBar', 'ShowStartupPanel', 'DWord', 0),
    @('popups', 'HKCU:\System\GameConfigStore', 'GameDVR_Enabled', 'DWord', 0),
    @('popups', 'HKCU:\Control Panel\Accessibility\StickyKeys', 'Flags', 'String', '506'),
    @('popups', 'HKCU:\Control Panel\Accessibility\ToggleKeys', 'Flags', 'String', '58'),
    @('popups', 'HKCU:\Control Panel\Accessibility\Keyboard Response', 'Flags', 'String', '122'),
    @('speed', 'HKCU:\Software\Microsoft\GameBar', 'AutoGameModeEnabled', 'DWord', 0),
    @('screensaver', 'HKCU:\Control Panel\Desktop', 'ScreenSaveActive', 'String', '0')
)
$machineValues = @(
    @('updates', 'HKLM:\SOFTWARE\Policies\Microsoft\Windows\WindowsUpdate\AU', 'NoAutoUpdate', 'DWord', 1),
    @('updates', 'HKLM:\SOFTWARE\Policies\Microsoft\Windows\WindowsUpdate\AU', 'NoAutoRebootWithLoggedOnUsers', 'DWord', 1),
    # Sharing updates with other computers. Windows protects that service (DoSvc), but not its setting.
    @('updates', 'HKLM:\SOFTWARE\Policies\Microsoft\Windows\DeliveryOptimization', 'DODownloadMode', 'DWord', 99),
    @('updates', 'HKLM:\SOFTWARE\Policies\Microsoft\WindowsStore', 'AutoDownload', 'DWord', 2),
    @('maintenance', 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Schedule\Maintenance', 'MaintenanceDisabled', 'DWord', 1),
    # Fast start: with it, "Shut down" only puts the old state of Windows on the disk.
    @('speed', 'HKLM:\SYSTEM\CurrentControlSet\Control\Session Manager\Power', 'HiberbootEnabled', 'DWord', 0),
    @('sleep', 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\System', 'InactivityTimeoutSecs', 'DWord', 0)
)
# --- programs of Windows that work in the background: group, name ---
$services = @(
    @('updates', 'wuauserv'), @('updates', 'UsoSvc'), @('updates', 'BITS'),
    @('updates', 'edgeupdate'), @('updates', 'edgeupdatem'), @('updates', 'gupdate'), @('updates', 'gupdatem'),
    @('updates', 'AdobeARMservice'), @('updates', 'MapsBroker'),
    @('indexing', 'WSearch'), @('indexing', 'SysMain'),
    @('maintenance', 'DiagTrack'), @('maintenance', 'WerSvc')
)
$tasks = @(
    @('updates', '\Microsoft\Windows\WindowsUpdate\', 'Scheduled Start'),
    @('updates', '\', 'MicrosoftEdgeUpdate*'), @('updates', '\', 'GoogleUpdate*'),
    @('maintenance', '\Microsoft\Windows\Defrag\', 'ScheduledDefrag'),
    @('maintenance', '\Microsoft\Windows\Application Experience\', '*'),
    @('maintenance', '\Microsoft\Windows\Customer Experience Improvement Program\', '*'),
    @('maintenance', '\Microsoft\Windows\DiskCleanup\', 'SilentCleanup'),
    @('maintenance', '\Microsoft\Windows\Diagnosis\', 'Scheduled'),
    @('maintenance', '\Microsoft\Windows\Maintenance\', 'WinSAT'),
    @('maintenance', '\Microsoft\Windows\SystemRestore\', 'SR'),
    @('maintenance', '\Microsoft\Windows\Chkdsk\', 'ProactiveScan'),
    @('maintenance', '\Microsoft\Windows\Servicing\', 'StartComponentCleanup'),
    @('antivirus', '\Microsoft\Windows\Windows Defender\', '*')
)

function Read-Value($Path, $Name) {
    if (-not (Test-Path -LiteralPath $Path)) { return $null }
    $key = Get-Item -LiteralPath $Path
    if ($key.GetValueNames() -notcontains $Name) { return $null }
    return $key.GetValue($Name, $null, 'DoNotExpandEnvironmentNames')
}
function Write-Value($Path, $Name, $Kind, $Value) {
    if (-not (Test-Path -LiteralPath $Path)) { New-Item -Path $Path -Force | Out-Null }
    New-ItemProperty -LiteralPath $Path -Name $Name -PropertyType $Kind -Value $Value -Force | Out-Null
}
# Each group collects what is not as it should be.
$wrong = @{}
function Wrong([string]$Group, [string]$What) {
    if (-not $wrong.ContainsKey($Group)) { $wrong[$Group] = New-Object System.Collections.ArrayList }
    if ($What) { [void]$wrong[$Group].Add($What) }
}
function Try-It([string]$Group, [string]$What, [scriptblock]$Block) {
    try { & $Block } catch { Wrong $Group "${What}: $($_.Exception.Message)" }
}

function Do-Values($Table) {
    foreach ($row in $Table) {
        $group, $path, $name, $kind, $value = $row
        Wrong $group ''
        $id = "value|$path|$name"
        if ($Do -eq 'On') {
            Try-It $group $name {
                $was = Read-Value $path $name
                Remember $id ([ordered]@{ path = $path; name = $name; kind = $kind; had = ($null -ne $was); value = $was })
                Write-Value $path $name $kind $value
            }
        }
        if ($Do -eq 'Off' -and $before.ContainsKey($id)) {
            Try-It $group $name {
                $was = $before[$id]
                if ($was.had) { Write-Value $path $name $kind $was.value }
                elseif (Test-Path -LiteralPath $path) { Remove-ItemProperty -LiteralPath $path -Name $name -ErrorAction SilentlyContinue }
                Forget $id
            }
        }
        if ($Do -ne 'Off' -and "$(Read-Value $path $name)" -ne "$value") { Wrong $group $name }
    }
}

function Do-Services {
    $modes = @{ 'Auto' = 'auto'; 'Manual' = 'demand'; 'Disabled' = 'disabled' }
    foreach ($row in $services) {
        $group, $name = $row
        Wrong $group ''
        $id = "service|$name"
        $now = Get-CimInstance Win32_Service -Filter "Name='$name'"
        if ($null -eq $now) { continue }
        if ($Do -eq 'On') {
            Try-It $group $name {
                $late = (Read-Value "HKLM:\SYSTEM\CurrentControlSet\Services\$name" 'DelayedAutostart') -eq 1
                $mode = $modes[$now.StartMode]
                if ($mode -eq 'auto' -and $late) { $mode = 'delayed-auto' }
                Remember $id ([ordered]@{ mode = $mode; ran = ($now.State -eq 'Running') })
                & sc.exe config $name start= disabled | Out-Null
                if ($now.State -ne 'Stopped') { Stop-Service -Name $name -Force -NoWait -ErrorAction SilentlyContinue }
            }
        }
        if ($Do -eq 'Off' -and $before.ContainsKey($id)) {
            Try-It $group $name {
                $was = $before[$id]
                & sc.exe config $name start= $was.mode | Out-Null
                if ($LASTEXITCODE) { throw 'Windows did not allow it.' }
                if ($was.ran) { Start-Service -Name $name -ErrorAction SilentlyContinue }
                Forget $id
            }
        }
        if ($Do -ne 'Off') {
            if ($Do -eq 'On') { Start-Sleep -Milliseconds 150 }
            $now = Get-CimInstance Win32_Service -Filter "Name='$name'"
            if ($now.StartMode -ne 'Disabled') { Wrong $group "$($now.DisplayName) can start" }
        }
    }
}

function Do-Tasks {
    foreach ($row in $tasks) {
        $group, $path, $name = $row
        Wrong $group ''
        foreach ($task in @(Get-ScheduledTask -TaskPath $path -TaskName $name -ErrorAction SilentlyContinue)) {
            $id = "task|$($task.TaskPath)|$($task.TaskName)"
            if ($Do -eq 'On' -and $task.State -ne 'Disabled') {
                Try-It $group $task.TaskName { Remember $id $true; $task | Disable-ScheduledTask | Out-Null }
            }
            if ($Do -eq 'Off' -and $before.ContainsKey($id)) {
                Try-It $group $task.TaskName { $task | Enable-ScheduledTask | Out-Null; Forget $id }
            }
            if ($Do -eq 'Check' -and $task.State -ne 'Disabled') { Wrong $group $task.TaskName }
        }
    }
}

# --- power: a plan of our own, so that putting it back is choosing the old one again ---
function Active-Plan { if ((& powercfg.exe /getactivescheme) -join ' ' -match '([0-9a-fA-F-]{36})') { return $Matches[1].ToLower() } }
function Do-Power {
    Wrong 'sleep' ''
    if ($Do -eq 'On') {
        Try-It 'sleep' 'power plan' {
            $now = Active-Plan
            if ($now -ne $plan) { Remember 'power' $now }
            & powercfg.exe /duplicatescheme 8c5e7fda-e8bf-4a96-9a85-a6e23a8c635c $plan 2>$null | Out-Null
            if ($LASTEXITCODE) { & powercfg.exe /duplicatescheme 381b4222-f694-41f0-9685-ff5bb260df2e $plan 2>$null | Out-Null }
            & powercfg.exe /changename $plan 'Ramba gig' 'Never sleeps. Made by Ramba Player.' | Out-Null
            $never = @(
                @('SUB_SLEEP', 'STANDBYIDLE', 0), @('SUB_SLEEP', 'HIBERNATEIDLE', 0), @('SUB_VIDEO', 'VIDEOIDLE', 0),
                @('SUB_DISK', 'DISKIDLE', 0), @('SUB_BUTTONS', 'PBUTTONACTION', 0), @('SUB_BUTTONS', 'SBUTTONACTION', 0),
                @('SUB_BUTTONS', 'LIDACTION', 0), @('SUB_PROCESSOR', 'PROCTHROTTLEMIN', 100),
                # USB ports and PCI Express never save power: a sound card must not drop out.
                @('2a737441-1930-4402-8d77-b2bebba308a3', '48e6b7a6-50f5-4782-a5d4-53bb8f07e226', 0),
                @('501a4d13-42af-4429-9fd1-a8218c268e20', 'ee12f906-d277-404b-b6da-e5fa1a576df5', 0)
            )
            foreach ($s in $never) {     # not every computer has every setting
                & powercfg.exe /setacvalueindex $plan $s[0] $s[1] $s[2] 2>$null | Out-Null
                & powercfg.exe /setdcvalueindex $plan $s[0] $s[1] $s[2] 2>$null | Out-Null
            }
            & powercfg.exe /setactive $plan | Out-Null
        }
    }
    if ($Do -eq 'Off' -and $before.ContainsKey('power')) {
        Try-It 'sleep' 'power plan' {
            & powercfg.exe /setactive $before['power'] | Out-Null
            if ((Active-Plan) -eq $plan) { throw 'the old plan is not there any more' }
            & powercfg.exe /delete $plan 2>$null | Out-Null
            Forget 'power'
        }
    }
    if ($Do -ne 'Off' -and (Active-Plan) -ne $plan) { Wrong 'sleep' 'this computer may go to sleep' }
}

# --- virus scanner: stays on, but starts no scan by itself and does not read along with the show ---
function Do-Antivirus {
    Wrong 'antivirus' ''
    if (-not (Get-Command Get-MpPreference -ErrorAction SilentlyContinue)) { return }
    $now = $null
    try { $now = Get-MpPreference } catch { return }     # another scanner is in charge
    if ($Do -eq 'On') {
        Try-It 'antivirus' 'Windows Defender' {
            Remember 'defender' ([ordered]@{ day = [int]$now.ScanScheduleDay; signatures = [int]$now.SignatureScheduleDay; excluded = [bool]($now.ExclusionPath -contains $Shows) })
            Set-MpPreference -ScanScheduleDay 8 -SignatureScheduleDay 8
            if ($Shows) { Add-MpPreference -ExclusionPath $Shows }
        }
    }
    if ($Do -eq 'Off' -and $before.ContainsKey('defender')) {
        Try-It 'antivirus' 'Windows Defender' {
            $was = $before['defender']
            Set-MpPreference -ScanScheduleDay $was.day -SignatureScheduleDay $was.signatures
            if ($Shows -and -not $was.excluded) { Remove-MpPreference -ExclusionPath $Shows }
            Forget 'defender'
        }
    }
    if ($Do -ne 'Off' -and [int](Get-MpPreference).ScanScheduleDay -ne 8) { Wrong 'antivirus' 'a scan can start by itself' }
}

# --- USB: a hub that saves power takes the sound card and the pedal with it ---
function Do-Usb {
    Wrong 'speed' ''
    $hubs = @()
    try { $hubs = @(Get-CimInstance -Namespace root/wmi -ClassName MSPower_DeviceEnable -ErrorAction Stop | Where-Object { $_.InstanceName -match '^USB\\ROOT_HUB' }) } catch { return }
    if ($Do -eq 'On') {
        $awake = @($hubs | Where-Object { $_.Enable })
        if ($awake.Count) {
            Try-It 'speed' 'USB' {
                $was = @($before['usb']) + @($awake | ForEach-Object { $_.InstanceName }) | Where-Object { $_ } | Select-Object -Unique
                $before['usb'] = @($was); Save-Before
                foreach ($h in $awake) { Set-CimInstance -InputObject $h -Property @{ Enable = $false } }
            }
        }
        $hubs = @(Get-CimInstance -Namespace root/wmi -ClassName MSPower_DeviceEnable | Where-Object { $_.InstanceName -match '^USB\\ROOT_HUB' })
    }
    if ($Do -eq 'Off' -and $before.ContainsKey('usb')) {
        Try-It 'speed' 'USB' {
            foreach ($h in $hubs) { if (@($before['usb']) -contains $h.InstanceName) { Set-CimInstance -InputObject $h -Property @{ Enable = $true } } }
            Forget 'usb'
        }
    }
    if ($Do -ne 'Off' -and @($hubs | Where-Object { $_.Enable }).Count) { Wrong 'speed' 'a USB port may go to sleep' }
}

# --- network: without it nothing arrives, not even what nobody thought of ---
function Do-Network {
    Wrong 'network' ''
    if ($Do -eq 'On' -and -not $KeepNetwork) {
        Try-It 'network' 'network' {
            $up = @(Get-NetAdapter -Physical | Where-Object { $_.Status -ne 'Disabled' -and $_.Status -ne 'Not Present' })
            $was = @($before['network']) + @($up | ForEach-Object { $_.InterfaceDescription }) | Where-Object { $_ } | Select-Object -Unique
            if ($up.Count) { $before['network'] = @($was); Save-Before }
            $up | Disable-NetAdapter -Confirm:$false
        }
        Try-It 'network' 'Bluetooth' {
            # Not when the keyboard or the mouse comes in over it: that is the spare for the footswitch.
            $typing = @(Get-PnpDevice -Class Keyboard, Mouse -PresentOnly -Status OK -ErrorAction SilentlyContinue | Where-Object { $_.InstanceId -match 'BTH' -or $_.InstanceId -match '\{00001124|\{00001812' })
            $blue = @(Get-PnpDevice -Class Bluetooth -PresentOnly -Status OK -ErrorAction SilentlyContinue | Where-Object { $_.InstanceId -match '^(USB|PCI|ACPI)' })
            if ($blue.Count -and -not $typing.Count) {
                $was = @($before['bluetooth']) + @($blue | ForEach-Object { $_.InstanceId }) | Where-Object { $_ } | Select-Object -Unique
                $before['bluetooth'] = @($was); Save-Before
                $blue | Disable-PnpDevice -Confirm:$false
            }
        }
    }
    if ($Do -eq 'Off' -and $before.ContainsKey('bluetooth')) {
        Try-It 'network' 'Bluetooth' { foreach ($id in @($before['bluetooth'])) { Enable-PnpDevice -InstanceId $id -Confirm:$false }; Forget 'bluetooth' }
    }
    if ($Do -eq 'Off' -and $before.ContainsKey('network')) {
        Try-It 'network' 'network' {
            foreach ($name in @($before['network'])) { Get-NetAdapter -InterfaceDescription $name -ErrorAction SilentlyContinue | Enable-NetAdapter -Confirm:$false }
            Forget 'network'
        }
    }
    if ($Do -ne 'Off') {
        if ($Do -eq 'On') { Start-Sleep -Seconds 1 }
        $up = @(Get-NetAdapter -Physical -ErrorAction SilentlyContinue | Where-Object { $_.Status -eq 'Up' })
        foreach ($a in $up) { Wrong 'network' "$($a.Name) is connected" }
    }
}

# --- the sounds of Windows itself ---
function Do-Sounds {
    Wrong 'sounds' ''
    $root = 'HKCU:\AppEvents\Schemes\Apps'
    if (-not (Test-Path -LiteralPath $root)) { return }
    $keys = @(Get-ChildItem -LiteralPath $root -ErrorAction SilentlyContinue | Get-ChildItem -ErrorAction SilentlyContinue | ForEach-Object { Join-Path $_.PSPath '.Current' } | Where-Object { Test-Path -LiteralPath $_ })
    if ($Do -eq 'On') {
        Try-It 'sounds' 'sounds' {
            $was = [ordered]@{ scheme = "$((Get-Item -LiteralPath 'HKCU:\AppEvents\Schemes').GetValue(''))"; list = @($keys | ForEach-Object { $v = (Get-Item -LiteralPath $_).GetValue('', $null, 'DoNotExpandEnvironmentNames'); if ($v) { [ordered]@{ key = $_; value = "$v" } } }) }
            Remember 'sounds' $was
            foreach ($k in $keys) { Set-Item -LiteralPath $k -Value '' }
            Set-Item -LiteralPath 'HKCU:\AppEvents\Schemes' -Value '.None'
        }
    }
    if ($Do -eq 'Off' -and $before.ContainsKey('sounds')) {
        Try-It 'sounds' 'sounds' {
            $was = $before['sounds']
            foreach ($e in @($was.list)) { if ($e) { Set-ItemProperty -LiteralPath $e.key -Name '(default)' -Value $e.value -Type ExpandString } }
            Set-Item -LiteralPath 'HKCU:\AppEvents\Schemes' -Value $was.scheme
            Forget 'sounds'
        }
    }
    if ($Do -ne 'Off') {
        $loud = @($keys | Where-Object { (Get-Item -LiteralPath $_).GetValue('') })
        if ($loud.Count) { Wrong 'sounds' "$($loud.Count) sounds of Windows can still be heard" }
    }
}

# --- programs somebody left open ---
function Do-Programs {
    Wrong 'programs' ''
    # These only copy files or wait for messages: they lose nothing when they are ended, and come
    # back at the next sign-in. Anything somebody works in is named and left alone.
    $quiet = 'claude', 'ChatGPT', 'Copilot', 'Telegram', 'Signal', 'iCloudServices', 'iCloudDrive', 'OneDrive', 'GoogleDriveFS', 'Dropbox', 'ms-teams', 'Teams', 'Slack', 'Discord', 'WhatsApp', 'Skype', 'PhoneExperienceHost', 'steam', 'EpicGamesLauncher', 'AdobeCollabSync', 'CreativeCloud', 'Widgets', 'GameBar', 'GameBarFTServer'
    $work = 'reaper', 'chrome', 'msedge', 'firefox', 'spotify', 'zoom', 'BOSS TONE STUDIO*', 'EXCEL', 'WINWORD', 'OUTLOOK', 'olk', 'obs64'
    if ($Do -eq 'On') { foreach ($p in $quiet) { Get-Process -Name $p -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue } ; Start-Sleep -Milliseconds 300 }
    if ($Do -ne 'Off') {
        $open = @(Get-Process -Name ($quiet + $work) -ErrorAction SilentlyContinue | Where-Object { $quiet -contains $_.ProcessName -or $_.MainWindowHandle -ne 0 } | Select-Object -ExpandProperty ProcessName -Unique)
        foreach ($p in $open) { Wrong 'programs' "$p is open" }
    }
}

# --- things only a person can put right ---
function Look-Restart {
    Wrong 'restart' ''
    $keys = 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\WindowsUpdate\Auto Update\RebootRequired', 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Component Based Servicing\RebootPending'
    foreach ($k in $keys) { if (Test-Path -LiteralPath $k) { Wrong 'restart' 'Windows is waiting to restart'; break } }
}

if ($Scope -eq 'User') {
    Do-Values $userValues
    Try-It 'sounds' 'sounds' { Do-Sounds }
    Try-It 'programs' 'programs' { Do-Programs }
    if ($Do -eq 'Check') { Try-It 'restart' 'restart' { Look-Restart } }
} else {
    Do-Values $machineValues
    Try-It 'sleep' 'power plan' { Do-Power }
    Try-It 'updates' 'services' { Do-Services }
    Try-It 'maintenance' 'tasks' { Do-Tasks }
    Try-It 'antivirus' 'antivirus' { Do-Antivirus }
    Try-It 'speed' 'USB' { Do-Usb }
    Try-It 'network' 'network' { Do-Network }
}
foreach ($group in $wrong.Keys) {
    $list = @($wrong[$group])
    Say $group ($list.Count -eq 0) (($list | Select-Object -Unique -First 6) -join '; ')
}
[IO.File]::WriteAllText($Out, (ConvertTo-Json -InputObject @($results) -Depth 4))
