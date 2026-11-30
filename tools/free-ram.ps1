# Frees memory: unloads AI models from Ollama (they reload when needed) and lists the
# apps using the most memory. It does not close any app.
$ErrorActionPreference = 'Continue'
$log = Join-Path $PSScriptRoot 'free-ram-log.txt'
function Get-Memory {
    $os = Get-CimInstance Win32_OperatingSystem
    $total = $os.TotalVisibleMemorySize / 1MB
    $used = $total - ($os.FreePhysicalMemory / 1MB)
    '{0:N1} GB used of {1:N1} GB ({2:N0}%)' -f $used, $total, ($used / $total * 100)
}
$out = @('Before: ' + (Get-Memory))
try {
    $loaded = @((Invoke-RestMethod -Uri 'http://127.0.0.1:11434/api/ps' -TimeoutSec 5).models)
    if ($loaded.Count -eq 0) { $out += 'No AI model was loaded in Ollama.' }
    foreach ($model in $loaded) {
        $body = @{ model = $model.name; keep_alive = 0 } | ConvertTo-Json -Compress
        $null = Invoke-RestMethod -Method Post -Uri 'http://127.0.0.1:11434/api/generate' -Body $body -ContentType 'application/json' -TimeoutSec 60
        $out += ('Unloaded AI model ' + $model.name + ' (' + [math]::Round($model.size / 1GB, 1) + ' GB)')
    }
} catch {
    $out += 'Ollama is not running, so there was no AI model to unload.'
}
Start-Sleep -Seconds 3
$out += 'After:  ' + (Get-Memory)
$out += ''
$out += 'Apps using the most memory:'
Get-Process | Group-Object ProcessName | ForEach-Object {
    [pscustomobject]@{ Name = $_.Name; MB = [math]::Round(($_.Group | Measure-Object WorkingSet64 -Sum).Sum / 1MB); Count = $_.Count }
} | Sort-Object MB -Descending | Select-Object -First 15 | ForEach-Object {
    $out += ('{0,-30} {1,7} MB   ({2} processes)' -f $_.Name, $_.MB, $_.Count)
}
$out | Set-Content -LiteralPath $log -Encoding UTF8
$out | ForEach-Object { Write-Host $_ }
