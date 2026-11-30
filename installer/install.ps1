# Runs inside TUF-Setup.exe: installs TUF to C:\Program Files\TUF.
$ErrorActionPreference = 'Stop'
$here = $PSScriptRoot
$principal = [Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
if (!$principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    $p = Start-Process powershell.exe -Verb RunAs -Wait -PassThru -ArgumentList @(
        '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', ('"' + $PSCommandPath + '"'))
    exit $p.ExitCode
}
Add-Type -AssemblyName System.Windows.Forms
$target = Join-Path $env:ProgramFiles 'TUF'
$data = Join-Path $env:LOCALAPPDATA 'TUF'
$powershell = Join-Path $env:WINDIR 'System32\WindowsPowerShell\v1.0\powershell.exe'
try {
    # Stop a running copy so its files can be replaced.
    Get-Process -Name 'TUF' -ErrorAction SilentlyContinue | Stop-Process -Force
    $pidFile = Join-Path $data 'agent.pid'
    if (Test-Path -LiteralPath $pidFile) {
        $agentPid = [int](Get-Content -LiteralPath $pidFile -Raw)
        $proc = Get-Process -Id $agentPid -ErrorAction SilentlyContinue
        if ($proc -and $proc.ProcessName -like 'python*') { Stop-Process -Id $agentPid -Force }
    }
    Start-Sleep -Milliseconds 500
    if (Test-Path -LiteralPath $target) {
        # Empty the folder instead of deleting it: an open Explorer window or another program
        # can hold the folder itself open, and then deleting it fails.
        for ($try = 1; $try -le 6; $try++) {
            try {
                Get-ChildItem -LiteralPath $target -Force | Remove-Item -Recurse -Force -ErrorAction Stop
                break
            } catch {
                if ($try -eq 6) { throw }
                Start-Sleep -Seconds 1
            }
        }
    }
    Expand-Archive -LiteralPath (Join-Path $here 'TUF.zip') -DestinationPath $target -Force

    $shell = New-Object -ComObject WScript.Shell
    $arguments = '-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "' + (Join-Path $target 'Tuf.ps1') + '"'
    $startMenu = Join-Path ([Environment]::GetFolderPath('CommonPrograms')) 'TUF.lnk'
    $startup = Join-Path ([Environment]::GetFolderPath('CommonStartup')) 'TUF.lnk'
    foreach ($path in @($startMenu, $startup)) {
        $link = $shell.CreateShortcut($path)
        $link.TargetPath = $powershell
        $link.Arguments = $arguments
        $link.WorkingDirectory = $target
        $link.WindowStyle = 7
        $link.IconLocation = (Join-Path $target 'TUF.exe') + ',0'
        $link.Description = 'TUF - your PC assistant'
        $link.Save()
    }

    $key = 'HKLM:\Software\Microsoft\Windows\CurrentVersion\Uninstall\TUF'
    $null = New-Item -Path $key -Force
    $values = @{
        DisplayName     = 'TUF'
        DisplayVersion  = '1.8.2'
        Publisher       = 'TUF'
        InstallLocation = $target
        DisplayIcon     = (Join-Path $target 'TUF.exe')
        UninstallString = ('"' + $powershell + '" -NoProfile -ExecutionPolicy Bypass -File "' + (Join-Path $target 'uninstall.ps1') + '"')
    }
    foreach ($name in $values.Keys) { $null = New-ItemProperty -Path $key -Name $name -Value $values[$name] -PropertyType String -Force }
    foreach ($name in @('NoModify', 'NoRepair')) { $null = New-ItemProperty -Path $key -Name $name -Value 1 -PropertyType DWord -Force }

    $null = [Windows.Forms.MessageBox]::Show(
        "TUF is installed in $target.`n`nIt starts now and with Windows. The first start sets up Python packages (about a minute).`n`nStop any task: Ctrl+Alt+Q.",
        'TUF Setup', 'OK', 'Information')
    # Opening the shortcut through Explorer starts TUF as you, not as administrator.
    Start-Process -FilePath (Join-Path $env:WINDIR 'explorer.exe') -ArgumentList ('"' + $startMenu + '"')
} catch {
    $null = [Windows.Forms.MessageBox]::Show('TUF setup failed: ' + $_.Exception.Message, 'TUF Setup', 'OK', 'Error')
    exit 1
}
