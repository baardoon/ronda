#!powershell

# Whether this Windows can be updated, and whether it waits for a reboot.
#AnsibleRequires -CSharpUtil Ansible.Basic

$spec = @{
    options = @{
        min_build = @{ type = 'int'; default = 0 }
        min_free_mb = @{ type = 'int'; default = 0 }
    }
    supports_check_mode = $true
}
$module = [Ansible.Basic.AnsibleModule]::Create($args, $spec)

function Get-Waiting {
    $keys = 'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\WindowsUpdate\Auto Update\RebootRequired',
        'HKLM:\SOFTWARE\Microsoft\Windows\CurrentVersion\Component Based Servicing\RebootPending'
    [bool]($keys | Where-Object { Test-Path -LiteralPath $_ })
}

$system = Get-CimInstance -ClassName Win32_OperatingSystem
$module.Result.system = $system.Caption
$module.Result.build = [int]$system.BuildNumber
$module.Result.reboot_required = Get-Waiting

if ($module.Params.min_build) {
    # 1 is a desktop; 2 and 3 are servers.
    if ($system.ProductType -eq 1 -or [int]$system.BuildNumber -lt $module.Params.min_build) {
        $module.FailJson("$($system.Caption) is not supported yet: it needs Windows Server 2022 or later.")
    }
    $me = [Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
    if (-not $me.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
        $module.FailJson("The user is not an administrator.")
    }
    $update = Get-Service -Name wuauserv -ErrorAction SilentlyContinue
    if (-not $update -or $update.StartType -eq 'Disabled') {
        $module.FailJson("The Windows Update service is disabled.")
    }
    $disk = Get-CimInstance -ClassName Win32_LogicalDisk -Filter "DeviceID='$($system.SystemDrive)'"
    $free = [math]::Floor($disk.FreeSpace / 1MB)
    if ($free -lt $module.Params.min_free_mb) {
        $module.FailJson("Only $free MB free in $($system.SystemDrive), $($module.Params.min_free_mb) MB required.")
    }
}
$module.ExitJson()
