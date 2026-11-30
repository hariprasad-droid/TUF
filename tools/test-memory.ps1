# Runs one small TUF task and records time, model and memory. Writes memory-test-log.txt.
$ErrorActionPreference = 'Continue'
$log = Join-Path $PSScriptRoot 'memory-test-log.txt'
$lines = @()
function Ram { $o = Get-CimInstance Win32_OperatingSystem; '{0:N1} GB used of {1:N1} GB' -f (($o.TotalVisibleMemorySize - $o.FreePhysicalMemory) / 1MB), ($o.TotalVisibleMemorySize / 1MB) }
function OllamaMB { '{0:N0} MB' -f (((Get-Process -Name 'ollama*', 'llama*' -ErrorAction SilentlyContinue | Measure-Object WorkingSet64 -Sum).Sum) / 1MB) }
$key = ((Get-Content (Join-Path $env:LOCALAPPDATA 'TUF\private\agent.env') -Raw).Trim() -replace '^TUF_TOKEN=', '')
$lines += 'Before:  RAM ' + (Ram) + ', Ollama ' + (OllamaMB)
$job = Start-Job -ArgumentList $key -ScriptBlock {
    param($key)
    $w = [Diagnostics.Stopwatch]::StartNew()
    try {
        $r = Invoke-RestMethod -Uri 'http://127.0.0.1:8765/task' -Method Post -TimeoutSec 900 -Headers @{ 'X-Tuf-Token' = $key } `
            -ContentType 'application/json' -Body (@{ prompt = 'How much RAM and battery do I have right now? Answer in one short sentence.'; voice = $false } | ConvertTo-Json)
        '{0:N1}s model={1} steps={2} answer={3}' -f $w.Elapsed.TotalSeconds, $r.model, $r.steps, $r.answer
    } catch { 'task failed after {0:N1}s: {1}' -f $w.Elapsed.TotalSeconds, $_.Exception.Message }
}
$peak = $null
while ($job.State -eq 'Running') {
    Start-Sleep -Milliseconds 700
    try {
        foreach ($m in (Invoke-RestMethod -Uri 'http://127.0.0.1:11434/api/ps' -TimeoutSec 3).models) {
            $peak = '{0}: total {1:N2} GB, on graphics card {2:N2} GB, in normal RAM {3:N2} GB' -f $m.name, ($m.size / 1GB), ($m.size_vram / 1GB), (($m.size - $m.size_vram) / 1GB)
            $peakRam = 'While working: RAM ' + (Ram) + ', Ollama ' + (OllamaMB)
        }
    } catch {}
}
$lines += 'Task:    ' + ((Receive-Job $job) -join ' ')
$lines += 'Model:   ' + $peak
$lines += $peakRam
Start-Sleep -Seconds 3
$loaded = (Invoke-RestMethod -Uri 'http://127.0.0.1:11434/api/ps' -TimeoutSec 3).models | ForEach-Object { $_.name }
$lines += 'After:   RAM ' + (Ram) + ', Ollama ' + (OllamaMB) + ', models still loaded: ' + ($(if ($loaded) { $loaded -join ', ' } else { 'none' }))
$lines | Set-Content -LiteralPath $log -Encoding UTF8
$lines | Write-Host
Start-Sleep -Seconds 5
