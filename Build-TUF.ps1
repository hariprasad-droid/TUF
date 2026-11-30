# Builds TUF.exe and dist\TUF-Setup.exe with the C# compiler that comes with Windows
# (.NET Framework 4). Double-click "Build TUF Setup.cmd", or run:
#   powershell -ExecutionPolicy Bypass -File .\Build-TUF.ps1
# Add -Install to run the setup right after building.
param([switch]$Install)
$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$build = Join-Path $root 'build'
$stage = Join-Path $build 'TUF'
$dist = Join-Path $root 'dist'
$setup = Join-Path $dist 'TUF-Setup.exe'
$installer = Join-Path $root 'installer'
$icon = Join-Path $installer 'tuf.ico'
$log = Join-Path $root 'build-log.txt'
Set-Content -LiteralPath $log -Value ('TUF build ' + (Get-Date -Format 's')) -Encoding UTF8

function Log([string]$text, [string]$color = 'Gray') {
    Write-Host $text -ForegroundColor $color
    Add-Content -LiteralPath $log -Value $text -Encoding UTF8
}

trap {
    Log ('BUILD FAILED: ' + $_.Exception.Message) 'Red'
    exit 1
}

function Invoke-Csc([string]$what, [string[]]$arguments) {
    $output = & $script:csc @arguments
    $ok = $LASTEXITCODE -eq 0
    foreach ($line in @($output)) { if ($line) { Log ([string]$line) 'Yellow' } }
    if (!$ok) { throw "Compiling $what failed (see the compiler messages above)." }
}

Log '1/4  Preparing folders'
if (Test-Path -LiteralPath $build) { Remove-Item -LiteralPath $build -Recurse -Force }
$null = New-Item -ItemType Directory -Force -Path $stage, $dist

$framework = Join-Path $env:WINDIR 'Microsoft.NET\Framework64\v4.0.30319'
if (!(Test-Path -LiteralPath (Join-Path $framework 'csc.exe'))) { $framework = Join-Path $env:WINDIR 'Microsoft.NET\Framework\v4.0.30319' }
$script:csc = Join-Path $framework 'csc.exe'
if (!(Test-Path -LiteralPath $script:csc)) { throw 'The .NET Framework 4 C# compiler was not found.' }

Log '2/4  Compiling TUF.exe (the island)'
$wpf = Join-Path $framework 'WPF'
$island = Join-Path $root 'app\island'
$references = @("$wpf\PresentationCore.dll", "$wpf\PresentationFramework.dll", "$wpf\WindowsBase.dll",
                "$framework\System.Xaml.dll", "$framework\System.Net.Http.dll", "$framework\System.Web.Extensions.dll",
                "$framework\System.Windows.Forms.dll", "$framework\System.Drawing.dll")
$arguments = @('/nologo', '/codepage:65001', '/target:winexe', '/optimize+', ('/win32icon:' + $icon),
               ('/out:' + (Join-Path $stage 'TUF.exe'))) + @($references | ForEach-Object { '/reference:' + $_ }) +
             @(('/resource:' + (Join-Path $island 'Island.xaml') + ',Island.xaml'),
               ('/resource:' + (Join-Path $island 'Dashboard.xaml') + ',Dashboard.xaml'),
               (Join-Path $island 'Island.cs'), (Join-Path $island 'Dashboard.cs'))
Invoke-Csc 'TUF.exe' $arguments

Log '3/4  Packing the app'
Copy-Item -LiteralPath (Join-Path $root 'app\Tuf.ps1'), (Join-Path $root 'app\uninstall.ps1'), (Join-Path $root 'README.md') -Destination $stage
$backendOut = Join-Path $stage 'backend'
$null = New-Item -ItemType Directory -Force -Path (Join-Path $backendOut 'tests')
Get-ChildItem -LiteralPath (Join-Path $root 'app\backend') -File | Where-Object { $_.Extension -in '.py', '.ps1', '.txt' } |
    Copy-Item -Destination $backendOut
Get-ChildItem -LiteralPath (Join-Path $root 'app\backend\tests') -File -Filter '*.py' | Copy-Item -Destination (Join-Path $backendOut 'tests')
$zip = Join-Path $build 'TUF.zip'
Compress-Archive -Path (Join-Path $stage '*') -DestinationPath $zip -Force

Log '4/4  Building TUF-Setup.exe'
if (Test-Path -LiteralPath $setup) { Remove-Item -LiteralPath $setup -Force }
$arguments = @('/nologo', '/codepage:65001', '/target:winexe', '/optimize+', ('/win32icon:' + $icon),
               ('/win32manifest:' + (Join-Path $installer 'setup.manifest')), ('/out:' + $setup),
               ('/reference:' + (Join-Path $framework 'System.Windows.Forms.dll')),
               ('/resource:' + $zip + ',TUF.zip'), ('/resource:' + (Join-Path $installer 'install.ps1') + ',install.ps1'),
               (Join-Path $installer 'Setup.cs'))
Invoke-Csc 'TUF-Setup.exe' $arguments
if (!(Test-Path -LiteralPath $setup)) { throw 'TUF-Setup.exe was not created.' }

Log ''
Log ('BUILD OK: ' + $setup + ' (' + [math]::Round((Get-Item -LiteralPath $setup).Length / 1KB) + ' KB)') 'Green'
if ($Install) { Start-Process -FilePath $setup }
