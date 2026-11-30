param([switch]$StopActions)
# Review queued ticket proposals (Tuf.ps1 -Task Review). Only this console holds the approver key.
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Net.Http, System.Windows.Forms, System.Drawing
$clientHandler = [Net.Http.HttpClientHandler]::new()
$clientHandler.UseProxy = $false
$clientHandler.AllowAutoRedirect = $false
$client = [Net.Http.HttpClient]::new($clientHandler)
$client.BaseAddress = [Uri]'http://127.0.0.1:8765/'
$client.Timeout = [TimeSpan]::FromSeconds(25)

function Send-Decision([string]$route, [string]$ticket) {
    $body = @{ ticket = $ticket } | ConvertTo-Json -Compress
    $content = [Net.Http.StringContent]::new($body, [Text.Encoding]::UTF8, 'application/json')
    try {
        $result = $client.PostAsync($route, $content).GetAwaiter().GetResult()
        try { $null = $result.EnsureSuccessStatusCode() } catch { $result.Dispose(); throw }
        return $result
    } finally { $content.Dispose() }
}

try {
    $keyPath = Join-Path $env:LOCALAPPDATA 'TUF\private\approver.env'
    $line = (Get-Content -LiteralPath $keyPath -Raw).Trim()
    if ($line -cnotmatch '^TUF_APPROVER_TOKEN=([a-f0-9]{64})$') { throw 'Invalid local approver credential.' }
    $client.DefaultRequestHeaders.Add('X-Tuf-Approver', $Matches[1])
    if ($StopActions) {
        $result = $client.PostAsync('stop', $null).GetAwaiter().GetResult()
        try { $null = $result.EnsureSuccessStatusCode() } finally { $result.Dispose() }
        Write-Output 'Pending tickets cancelled and the current task stopped. Ticket actions stay off until the agent restarts.'
        return
    }
    $items = $client.GetStringAsync('pending').GetAwaiter().GetResult() | ConvertFrom-Json
    if (!$items) { Write-Output 'No proposals are waiting for review.'; return }
    foreach ($item in $items) {
        $label = switch ($item.action.name) {
            'open_app' { 'Open the Windows application ' + $item.action.target + '?' }
            'screenshot' { 'Capture the primary display once and show the image in this local window?' }
            default { throw 'Unrecognized action from the agent.' }
        }
        $choice = [Windows.Forms.MessageBox]::Show($label, 'TUF | Approve this action?', 'YesNo', 'Question', 'Button2')
        $route = if ($choice -eq 'Yes') { 'approve' } else { 'reject' }
        $result = Send-Decision $route $item.ticket
        try {
            if ($result.Content.Headers.ContentType.MediaType -eq 'image/png') {
                $stream = $result.Content.ReadAsStreamAsync().GetAwaiter().GetResult()
                $image = [Drawing.Image]::FromStream($stream)
                $window = [Windows.Forms.Form]::new()
                try {
                    $window.Text = 'TUF | Approved screenshot'
                    $window.ClientSize = [Drawing.Size]::new(900, 570)
                    $preview = [Windows.Forms.PictureBox]::new()
                    $preview.Dock = 'Fill'
                    $preview.SizeMode = 'Zoom'
                    $preview.Image = $image
                    $window.Controls.Add($preview)
                    $null = $window.ShowDialog()
                } finally { $window.Dispose(); $image.Dispose(); $stream.Dispose() }
            } else { Write-Output ('Review recorded for ' + $item.action.name + '.') }
        } finally { $result.Dispose() }
    }
} finally { $client.Dispose() }
