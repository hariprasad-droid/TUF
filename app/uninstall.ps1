# Removes TUF from this PC (Settings > Apps > TUF > Uninstall runs this).
$ErrorActionPreference = 'Stop'
$principal = [Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()
if (!$principal.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)) {
    $p = Start-Process powershell.exe -Verb RunAs -Wait -PassThru -ArgumentList @(
        '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', ('"' + $PSCommandPath + '"'))
    exit $p.ExitCode
}
Add-Type -AssemblyName System.Windows.Forms
$target = Join-Path $env:ProgramFiles 'TUF'
$data = Join-Path $env:LOCALAPPDATA 'TUF'
Set-Location $env:TEMP
try {
    Get-Process -Name 'TUF' -ErrorAction SilentlyContinue | Stop-Process -Force
    $pidFile = Join-Path $data 'agent.pid'
    if (Test-Path -LiteralPath $pidFile) {
        $agentPid = [int](Get-Content -LiteralPath $pidFile -Raw)
        $proc = Get-Process -Id $agentPid -ErrorAction SilentlyContinue
        if ($proc -and $proc.ProcessName -like 'python*') { Stop-Process -Id $agentPid -Force }
    }
    foreach ($folder in @([Environment]::GetFolderPath('CommonPrograms'), [Environment]::GetFolderPath('CommonStartup'))) {
        Remove-Item -LiteralPath (Join-Path $folder 'TUF.lnk') -Force -ErrorAction SilentlyContinue
    }
    Remove-Item -Path 'HKLM:\Software\Microsoft\Windows\CurrentVersion\Uninstall\TUF' -Recurse -Force -ErrorAction SilentlyContinue
    Start-Sleep -Milliseconds 500
    Remove-Item -LiteralPath $target -Recurse -Force -ErrorAction SilentlyContinue
    $answer = [Windows.Forms.MessageBox]::Show(
        "TUF is uninstalled.`n`nAlso delete your TUF data (settings, memory, history, logs, keys and its Python environment) in $data?",
        'TUF', 'YesNo', 'Question', 'Button2')
    if ($answer -eq 'Yes') { Remove-Item -LiteralPath $data -Recurse -Force -ErrorAction SilentlyContinue }
} catch {
    $null = [Windows.Forms.MessageBox]::Show('Uninstall failed: ' + $_.Exception.Message, 'TUF', 'OK', 'Error')
    exit 1
}
