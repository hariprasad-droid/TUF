# Restarts Ollama and records which graphics backend it found (CUDA is the fast one on NVIDIA).
$ErrorActionPreference = 'Continue'
$log = Join-Path $PSScriptRoot 'ollama-restart-log.txt'
$logs = Join-Path $env:LOCALAPPDATA 'Ollama'
Get-Process -Name 'ollama app', 'ollama', 'llama-server' -ErrorAction SilentlyContinue | Stop-Process -Force
Start-Sleep -Seconds 2
$app = Join-Path $env:LOCALAPPDATA 'Programs\Ollama\ollama app.exe'
if (Test-Path -LiteralPath $app) { Start-Process -FilePath $app } else { Start-Process -FilePath 'ollama' -ArgumentList 'serve' -WindowStyle Hidden }
$ok = $false
for ($i = 0; $i -lt 40 -and -not $ok; $i++) {
    Start-Sleep -Milliseconds 750
    try { $null = Invoke-RestMethod -Uri 'http://127.0.0.1:11434/api/version' -TimeoutSec 2; $ok = $true } catch {}
}
Start-Sleep -Seconds 4
$lines = @('Ollama answering: ' + $ok)
$lines += Select-String -LiteralPath (Join-Path $logs 'server.log') -Pattern 'inference compute|failure during|version=' |
    ForEach-Object { $_.Line.Substring(0, [Math]::Min(260, $_.Line.Length)) }
$lines | Set-Content -LiteralPath $log -Encoding UTF8
$lines | Write-Host
Start-Sleep -Seconds 4
