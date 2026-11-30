# Publishes the TUF project to GitHub as a public repository named TUF.
# Uses Git and the GitHub CLI on this PC; you sign in to GitHub yourself in the browser.
$ErrorActionPreference = 'Continue'
$Root = Split-Path $PSScriptRoot -Parent
$Log  = Join-Path $PSScriptRoot 'publish-log.txt'
Start-Transcript -Path $Log -Force | Out-Null

function Find-Exe($name, $paths) {
    $cmd = Get-Command $name -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    foreach ($p in $paths) { if (Test-Path $p) { return $p } }
    return $null
}
$git = Find-Exe 'git' @("$env:ProgramFiles\Git\cmd\git.exe", "$env:LOCALAPPDATA\Programs\Git\cmd\git.exe")
$gh  = Find-Exe 'gh'  @("$env:ProgramFiles\GitHub CLI\gh.exe", "$env:LOCALAPPDATA\Programs\GitHub CLI\gh.exe", "$env:LOCALAPPDATA\Microsoft\WinGet\Links\gh.exe")
Write-Host "git: $git"
Write-Host "gh:  $gh"
if (-not $git -or -not $gh) {
    Write-Host 'RESULT: MISSING TOOLS (Git and/or GitHub CLI are not installed).'
    Stop-Transcript | Out-Null; exit 1
}

# 1. Sign in to GitHub (opens your browser the first time).
& $gh auth status 2>&1 | Out-Host
if ($LASTEXITCODE -ne 0) {
    Write-Host ''
    Write-Host 'Sign in to GitHub: copy the one-time code shown below, then press Enter to open the browser.'
    & $gh auth login --hostname github.com --git-protocol https --web
    if ($LASTEXITCODE -ne 0) { Write-Host 'RESULT: SIGN-IN FAILED'; Stop-Transcript | Out-Null; exit 2 }
}
& $gh auth setup-git 2>&1 | Out-Host
$login = (& $gh api user --jq .login).Trim()
$id    = (& $gh api user --jq .id).Trim()
Write-Host "GitHub account: $login"

# 2. Make the local repository and the first commit.
Set-Location $Root
if (-not (Test-Path (Join-Path $Root '.git'))) { & $git init -b main | Out-Host }
& $git config user.name $login
& $git config user.email "$id+$login@users.noreply.github.com"
& $git add -A
Write-Host 'Files in the repository:'
& $git ls-files | Out-Host
& $git diff --cached --quiet
if ($LASTEXITCODE -ne 0) {
    & $git commit -q -m "TUF 1.8.2: Windows AI assistant with full PC control" -m "Local Ollama brain or online services (incl. Ollama Cloud), Dynamic Island UI, dashboard, browser, Office, mouse and keyboard control, study mode." | Out-Host
}

# 3. Create the GitHub repository (public) and push.
& $git remote get-url origin 2>$null | Out-Null
if ($LASTEXITCODE -ne 0) {
    & $gh repo view "$login/TUF" 2>$null | Out-Null
    if ($LASTEXITCODE -eq 0) {
        & $git remote add origin "https://github.com/$login/TUF.git"
    } else {
        & $gh repo create TUF --public --source $Root --remote origin --description 'TUF - a Windows AI assistant that controls the whole PC (local Ollama or cloud models, Dynamic Island UI)' 2>&1 | Out-Host
    }
}
& $git push -u origin main 2>&1 | Out-Host
if ($LASTEXITCODE -eq 0) {
    & $gh repo edit "$login/TUF" --add-topic ai-assistant --add-topic windows --add-topic ollama --add-topic automation --add-topic python 2>&1 | Out-Null
    Write-Host "RESULT: PUBLISHED https://github.com/$login/TUF"
} else {
    Write-Host 'RESULT: PUSH FAILED'
}
Stop-Transcript | Out-Null
