# TUF launcher. The Start menu shortcut runs this with no arguments (-Task Launch).
param(
    [ValidateSet('Launch', 'FirstRun', 'Setup', 'Start', 'Stop', 'Status', 'Ask', 'TestOllama', 'Listen',
                 'Vision', 'LightModel', 'Test', 'Review', 'StopActions', 'Settings', 'Logs')]
    [string]$Task = 'Launch',
    [string]$Prompt
)
$ErrorActionPreference = 'Stop'
$App = $PSScriptRoot
$Backend = Join-Path $App 'backend'
$Data = Join-Path $env:LOCALAPPDATA 'TUF'
$Private = Join-Path $Data 'private'
$Venv = Join-Path $Data 'venv'
$Python = Join-Path $Venv 'Scripts\python.exe'
$Requirements = Join-Path $Backend 'requirements.txt'
$env:PYTHONPYCACHEPREFIX = Join-Path $Data 'pycache'
$env:PYTHONUTF8 = '1'

function Show-Message([string]$text, [string]$icon = 'Error') {
    Add-Type -AssemblyName System.Windows.Forms
    $null = [Windows.Forms.MessageBox]::Show($text, 'TUF', 'OK', $icon)
}

function Test-Port([int]$port) {
    $client = [Net.Sockets.TcpClient]::new()
    try { return $client.ConnectAsync('127.0.0.1', $port).Wait(400) -and $client.Connected }
    catch { return $false }
    finally { $client.Dispose() }
}

function Test-Ready {
    if (!(Test-Path -LiteralPath $Python)) { return $false }
    if (!(Test-Path -LiteralPath (Join-Path $Private 'agent.env'))) { return $false }
    & $Python -c "import importlib.metadata as m,sys; from pathlib import Path; pairs=[s.split('==') for s in Path(sys.argv[1]).read_text().splitlines() if '==' in s]; have={d.metadata['Name'].lower().replace('_','-'):d.version for d in m.distributions()}; sys.exit(any(have.get(k.lower())!=v for k,v in pairs))" $Requirements
    return $LASTEXITCODE -eq 0
}

function Initialize-Tuf {
    Write-Host 'Setting up TUF (first run only)...'
    $null = New-Item -ItemType Directory -Force -Path $Data, $Private
    $acl = Get-Acl -LiteralPath $Private
    if (!$acl.AreAccessRulesProtected) {
        # Only you and SYSTEM can open TUF's credentials.
        $acl.SetAccessRuleProtection($true, $false)
        $me = [Security.Principal.WindowsIdentity]::GetCurrent().User
        $system = [Security.Principal.SecurityIdentifier]::new('S-1-5-18')
        foreach ($identity in @($me, $system)) {
            $rule = [Security.AccessControl.FileSystemAccessRule]::new($identity, 'FullControl', 'ContainerInherit,ObjectInherit', 'None', 'Allow')
            $acl.AddAccessRule($rule)
        }
        Set-Acl -LiteralPath $Private -AclObject $acl
    }
    if (!(Test-Path -LiteralPath $Python)) {
        Write-Host 'Creating the Python environment...'
        if (Get-Command uv -ErrorAction SilentlyContinue) { & uv venv --python 3.12 $Venv }
        elseif (Get-Command py -ErrorAction SilentlyContinue) { & py -3.12 -m venv $Venv }
        elseif (Get-Command python -ErrorAction SilentlyContinue) { & python -m venv $Venv }
        else { throw 'Python 3.12 is needed. Install it from python.org (or install uv), then open TUF again.' }
        if ($LASTEXITCODE -ne 0 -or !(Test-Path -LiteralPath $Python)) { throw 'Creating the Python environment failed.' }
    }
    if (!(Test-Ready)) {
        Write-Host 'Installing Python packages...'
        if (Get-Command uv -ErrorAction SilentlyContinue) {
            & uv pip install --python $Python -r $Requirements
        } else {
            & $Python -m ensurepip --upgrade
            & $Python -m pip install --disable-pip-version-check -r $Requirements
        }
        if ($LASTEXITCODE -ne 0) { throw 'Installing the Python packages failed. Check your internet connection and try again.' }
    }
    & $Python (Join-Path $Backend 'config.py')
    if ($LASTEXITCODE -ne 0) { throw 'Creating TUF credentials failed.' }
}

function Set-OllamaLowMemory {
    # Flash attention + 8-bit context cache roughly halve the model's working memory;
    # one loaded model at a time stops the text and vision models sitting in RAM together.
    $wanted = @{ OLLAMA_FLASH_ATTENTION = '1'; OLLAMA_KV_CACHE_TYPE = 'q8_0'; OLLAMA_MAX_LOADED_MODELS = '1' }
    $changed = $false
    foreach ($name in $wanted.Keys) {
        if ([Environment]::GetEnvironmentVariable($name, 'User') -ne $wanted[$name]) {
            [Environment]::SetEnvironmentVariable($name, $wanted[$name], 'User')
            $changed = $true
        }
        Set-Item -Path ("env:" + $name) -Value $wanted[$name]
    }
    if ($changed -and (Test-Port 11434)) {
        # Restart Ollama once so it picks the settings up.
        Get-Process -Name 'ollama app', 'ollama' -ErrorAction SilentlyContinue | Stop-Process -Force
        Start-Sleep -Seconds 2
    }
}

function Start-OllamaProcess {
    # Start Ollama's server on its own, hidden: no Ollama window pops up. (Closing that window
    # quits Ollama, which left TUF without its AI after every sign-in.)
    $exe = Join-Path $env:LOCALAPPDATA 'Programs\Ollama\ollama.exe'
    if (!(Test-Path -LiteralPath $exe)) {
        $found = Get-Command ollama -ErrorAction SilentlyContinue
        $exe = if ($found) { $found.Source } else { '' }
    }
    if ($exe) {
        $log = Join-Path $Data 'ollama-server.log'
        Start-Process -FilePath 'cmd.exe' -WindowStyle Hidden -ArgumentList ('/c ""' + $exe + '" serve > "' + $log + '" 2>&1"')
    } else {
        $tray = Join-Path $env:LOCALAPPDATA 'Programs\Ollama\ollama app.exe'
        if (Test-Path -LiteralPath $tray) { Start-Process -FilePath $tray }
        else { throw 'Ollama is not installed. Get it from ollama.com, then open TUF again.' }
    }
    for ($i = 0; $i -lt 40 -and !(Test-Port 11434); $i++) { Start-Sleep -Milliseconds 500 }
}

function Get-OllamaStartLog {
    # Log lines written since Ollama last started (by its own app, or hidden by TUF).
    $log = @((Join-Path $env:LOCALAPPDATA 'Ollama\server.log'), (Join-Path $Data 'ollama-server.log')) |
        Where-Object { Test-Path -LiteralPath $_ } | Sort-Object { (Get-Item -LiteralPath $_).LastWriteTime } | Select-Object -Last 1
    if (!$log) { return '' }
    $lines = @(Get-Content -LiteralPath $log -Tail 4000 -ErrorAction SilentlyContinue)
    for ($i = $lines.Count - 1; $i -ge 0; $i--) {
        if ($lines[$i] -like '*msg="server config"*') { return ($lines[$i..($lines.Count - 1)] -join "`n") }
    }
    return ''
}

function Repair-OllamaGpu {
    # At sign-in Ollama sometimes starts before the NVIDIA driver is ready. It then falls back to
    # the much slower Vulkan backend for the whole session. Restart it once when that happened.
    $recent = ''
    for ($i = 0; $i -lt 40; $i++) {
        $recent = Get-OllamaStartLog
        if ($recent -match 'inference compute') { break }
        Start-Sleep -Milliseconds 500
    }
    if ($recent -notmatch 'failure during llama-server GPU discovery' -or $recent -match 'library=CUDA' -or $recent -notmatch 'NVIDIA') { return }
    Get-Process -Name 'ollama app', 'ollama', 'llama-server' -ErrorAction SilentlyContinue | Stop-Process -Force
    Start-Sleep -Seconds 3
    Start-OllamaProcess
}

function Start-Ollama {
    Set-OllamaLowMemory
    if (!(Test-Port 11434)) { Start-OllamaProcess }
    Repair-OllamaGpu
}

function Test-OurAgent {
    try {
        $key = ((Get-Content -LiteralPath (Join-Path $Private 'agent.env') -Raw).Trim() -replace '^TUF_TOKEN=', '')
        $reply = Invoke-WebRequest -UseBasicParsing -Uri 'http://127.0.0.1:8765/status' -Headers @{ 'X-Tuf-Token' = $key } -TimeoutSec 4
        return $reply.StatusCode -eq 200
    } catch { return $false }
}

function Stop-Agent {
    $pidFile = Join-Path $Data 'agent.pid'
    if (Test-Path -LiteralPath $pidFile) {
        $agentPid = [int](Get-Content -LiteralPath $pidFile -Raw)
        $proc = Get-Process -Id $agentPid -ErrorAction SilentlyContinue
        if ($proc -and $proc.ProcessName -like 'python*') { Stop-Process -Id $agentPid -Force }
        Remove-Item -LiteralPath $pidFile -Force -ErrorAction SilentlyContinue
    }
}

function Start-Agent {
    if (Test-Port 8765) {
        if (Test-OurAgent) { return }
        # Something else holds the port. The old JARVIS prototype used the same one.
        $owner = Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
        $info = if ($owner) { Get-CimInstance Win32_Process -Filter "ProcessId=$($owner.OwningProcess)" } else { $null }
        if ($info -and $info.CommandLine -match 'agent:app') {
            Stop-Process -Id $owner.OwningProcess -Force
            Start-Sleep -Seconds 1
        } else {
            throw 'Port 8765 is used by another program. Close it, then open TUF again.'
        }
    }
    Start-Process -FilePath $Python -ArgumentList ('"' + (Join-Path $Backend 'run.py') + '"') -WorkingDirectory $Backend -WindowStyle Hidden
    for ($i = 0; $i -lt 60 -and !(Test-Port 8765); $i++) { Start-Sleep -Milliseconds 500 }
    if (!(Test-Port 8765)) { throw ('The TUF agent did not start. See ' + (Join-Path $Data 'agent.log')) }
}

switch ($Task) {
    'Launch' {
        try {
            if (!(Test-Ready)) {
                $setup = Start-Process -FilePath 'powershell.exe' -Wait -PassThru -ArgumentList @(
                    '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', ('"' + $PSCommandPath + '"'), '-Task', 'FirstRun')
                if ($setup.ExitCode -ne 0) { exit 1 }
            }
            # The island (and its tray icon) starts first and shows "Agent offline" until the agent is ready.
            Start-Process -FilePath (Join-Path $App 'TUF.exe') -WorkingDirectory $App
            Start-Ollama
            Start-Agent
        } catch {
            Show-Message $_.Exception.Message
            exit 1
        }
    }
    'FirstRun' {
        $Host.UI.RawUI.WindowTitle = 'TUF setup'
        try { Initialize-Tuf; Write-Host 'Done.' }
        catch { Write-Host $_.Exception.Message -ForegroundColor Red; Read-Host 'Press Enter to close'; exit 1 }
    }
    'Setup' { Initialize-Tuf; Write-Output "TUF is set up. Data folder: $Data" }
    'Start' {
        Initialize-Tuf
        Start-Ollama
        Push-Location $Backend
        try { & $Python run.py --console } finally { Pop-Location }
    }
    'Stop' {
        Stop-Agent
        Get-Process -Name 'TUF' -ErrorAction SilentlyContinue | Stop-Process -Force
        Write-Output 'TUF stopped.'
    }
    'Status' { & $Python (Join-Path $Backend 'client.py') }
    'Ask' {
        if (!$Prompt) { throw 'Add -Prompt "what TUF should do".' }
        & $Python (Join-Path $Backend 'client.py') $Prompt
    }
    'TestOllama' { & $Python (Join-Path $Backend 'brain.py') }
    'Listen' { & powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $Backend 'speech.ps1') -Mode Listen; Write-Output '' }
    'Vision' { & ollama pull qwen3-vl:4b }
    'LightModel' { & ollama pull qwen3.5:2b-q4_K_M }
    'Test' {
        Push-Location $Backend
        try { & $Python -m unittest discover -s tests -v } finally { Pop-Location }
    }
    'Review' { & (Join-Path $Backend 'HumanConsole.ps1') }
    'StopActions' { & (Join-Path $Backend 'HumanConsole.ps1') -StopActions }
    'Settings' { Start-Process notepad.exe (Join-Path $Data 'settings.json') }
    'Logs' { Start-Process notepad.exe (Join-Path $Data 'agent.log') }
}
