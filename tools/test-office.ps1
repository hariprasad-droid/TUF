# Tries every Office action on throwaway files in %TEMP%\tuf-office-test and writes office-test-log.txt.
$ErrorActionPreference = 'Continue'
$script = Join-Path $PSScriptRoot '..\app\backend\office.ps1'
$dir = Join-Path $env:TEMP 'tuf-office-test'
Remove-Item -LiteralPath $dir -Recurse -Force -ErrorAction SilentlyContinue
$null = New-Item -ItemType Directory -Path $dir
$log = Join-Path $PSScriptRoot 'office-test-log.txt'
$script:results = @()
function Test-Action([string]$action, $details) {
    $env:TUF_ARGS = ($details | ConvertTo-Json -Depth 6 -Compress)
    $watch = [Diagnostics.Stopwatch]::StartNew()
    $out = & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $script $action 2>&1 | Out-String
    $script:results += ('[{0}] {1:N1}s exit={2}: {3}' -f $action, $watch.Elapsed.TotalSeconds, $LASTEXITCODE, $out.Trim())
    Write-Host $script:results[-1]
}
Test-Action 'excel_write' @{ path = "$dir\marks.xlsx"; sheet = 'Marks'; values = @(@('Name', 'Marks'), @('Hari', 90), @('Total', '=SUM(B2:B2)')); bold_header = $true }
Test-Action 'excel_read' @{ path = "$dir\marks.xlsx" }
Test-Action 'word_write' @{ path = "$dir\report.docx"; text = "# TUF report`n- first point`n- second point`nPlain line"; mode = 'append' }
Test-Action 'word_read' @{ path = "$dir\report.docx" }
Test-Action 'ppt_write' @{ path = "$dir\deck.pptx"; slides = @(@{ title = 'TUF'; bullets = @('Made by TUF') }, @{ title = 'Second'; bullets = @('a', 'b') }) }
Test-Action 'ppt_read' @{ path = "$dir\deck.pptx" }
Test-Action 'pdf' @{ path = "$dir\report.docx"; output = "$dir\report.pdf" }
$script:results += (Get-ChildItem -LiteralPath $dir | ForEach-Object { 'file: ' + $_.Name + ' ' + $_.Length + ' bytes' })
$script:results += 'Office processes still running: ' + ((Get-Process -Name EXCEL, WINWORD, POWERPNT -ErrorAction SilentlyContinue | ForEach-Object { $_.Name }) -join ', ')
$script:results | Set-Content -LiteralPath $log -Encoding UTF8
Write-Host 'Done.'
