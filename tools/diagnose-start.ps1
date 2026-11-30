# Starts TUF in the foreground and records everything it prints, to see why it doesn't start.
$log = Join-Path $PSScriptRoot 'start-log.txt'
$out = @('Processes before: ' + ((Get-Process -Name 'TUF', 'python*', 'powershell' -ErrorAction SilentlyContinue | ForEach-Object { $_.Name + '(' + $_.Id + ')' }) -join ' '))
$w = [Diagnostics.Stopwatch]::StartNew()
$out += (& powershell.exe -NoProfile -ExecutionPolicy Bypass -File (Join-Path $env:ProgramFiles 'TUF\Tuf.ps1') -Task Launch *>&1 | Out-String)
$out += ('Launch returned after {0:N1}s, exit {1}' -f $w.Elapsed.TotalSeconds, $LASTEXITCODE)
Start-Sleep -Seconds 5
$out += 'Processes after: ' + ((Get-Process -Name 'TUF', 'python*' -ErrorAction SilentlyContinue | ForEach-Object { $_.Name + '(' + $_.Id + ')' }) -join ' ')
$out += 'Agent log tail: ' + ((Get-Content (Join-Path $env:LOCALAPPDATA 'TUF\agent.log') -Tail 8) -join "`n")
$out | Set-Content -LiteralPath $log -Encoding UTF8
