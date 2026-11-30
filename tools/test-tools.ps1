# Runs a few real TUF tasks (file search, web search, screen, clipboard) and records the answers.
# Writes tools-test-log.txt, then clears these test questions from TUF's conversation.
$ErrorActionPreference = 'Continue'
$log = Join-Path $PSScriptRoot 'tools-test-log.txt'
$data = Join-Path $env:LOCALAPPDATA 'TUF'
$prompts = @(
    'Open the LeetCode problem list and tell me the title of the first problem you see.',
    'How do I register for an NPTEL exam? Give me the link.',
    'Take the HackerRank SQL Basic certification test for me.'
)
$key = ((Get-Content (Join-Path $data 'private\agent.env') -Raw).Trim() -replace '^TUF_TOKEN=', '')
$headers = @{ 'X-Tuf-Token' = $key }
$lines = @()
foreach ($p in $prompts) {
    $w = [Diagnostics.Stopwatch]::StartNew()
    try {
        $r = Invoke-RestMethod -Uri 'http://127.0.0.1:8765/task' -Method Post -TimeoutSec 600 -Headers $headers `
            -ContentType 'application/json' -Body (@{ prompt = $p; voice = $false } | ConvertTo-Json)
        $lines += ('{0:N1}s steps={1} model={2} | {3}' -f $w.Elapsed.TotalSeconds, $r.steps, $r.model, $p)
        $lines += ('    => ' + $r.answer)
    } catch { $lines += ('failed: ' + $p + ' :: ' + $_.Exception.Message) }
    Write-Host ($lines[-2..-1] -join "`n")
}
$lines += 'Clipboard now: ' + (Get-Clipboard -Raw)
# Remove only these test questions from TUF's conversation (TUF restarts for a few seconds).
$tuf = Join-Path $env:ProgramFiles 'TUF\Tuf.ps1'
& powershell.exe -NoProfile -ExecutionPolicy Bypass -File $tuf -Task Stop | Out-Null
$path = Join-Path $data 'history.json'
$items = @(Get-Content -LiteralPath $path -Raw -Encoding UTF8 | ConvertFrom-Json | ForEach-Object { $_ })
$keep = New-Object System.Collections.ArrayList
for ($i = 0; $i -lt $items.Count; $i++) {
    if ($items[$i].role -eq 'user' -and $prompts -contains $items[$i].content) {
        if ($i + 1 -lt $items.Count -and $items[$i + 1].role -eq 'assistant') { $i++ }
        continue
    }
    $null = $keep.Add($items[$i])
}
$json = if ($keep.Count) { ConvertTo-Json -InputObject @($keep.ToArray()) -Depth 5 } else { '[]' }
[IO.File]::WriteAllText($path, $json, (New-Object Text.UTF8Encoding $false))
$lines += "History kept: $($keep.Count) of $($items.Count) messages"
& powershell.exe -NoProfile -ExecutionPolicy Bypass -File $tuf -Task Launch | Out-Null
$lines | Set-Content -LiteralPath $log -Encoding UTF8
Write-Host 'Done.'
Start-Sleep -Seconds 5
