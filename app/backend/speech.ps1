# Offline voice for TUF using Windows' built-in speech engines.
# Listen: records one phrase from the default microphone and prints the text.
# Speak: reads the text in the TUF_TEXT environment variable aloud.
param([ValidateSet('Listen', 'Speak')][string]$Mode = 'Listen', [int]$Seconds = 12)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
Add-Type -AssemblyName System.Speech

if ($Mode -eq 'Speak') {
    $voice = [System.Speech.Synthesis.SpeechSynthesizer]::new()
    try {
        $voice.SetOutputToDefaultAudioDevice()
        $voice.Speak([string]$env:TUF_TEXT)
    } finally { $voice.Dispose() }
    return
}

$installed = [System.Speech.Recognition.SpeechRecognitionEngine]::InstalledRecognizers()
$culture = [Globalization.CultureInfo]::CurrentUICulture.Name
$info = $installed | Where-Object { $_.Culture.Name -eq $culture } | Select-Object -First 1
if (-not $info) { $info = $installed | Where-Object { $_.Culture.Name -like 'en-*' } | Select-Object -First 1 }
if (-not $info) { $info = $installed | Select-Object -First 1 }
if (-not $info) {
    [Console]::Error.WriteLine('No Windows speech recognizer is installed. Add English speech in Settings > Time & language > Speech.')
    exit 3
}
$engine = [System.Speech.Recognition.SpeechRecognitionEngine]::new($info)
try {
    $engine.SetInputToDefaultAudioDevice()
    $engine.LoadGrammar([System.Speech.Recognition.DictationGrammar]::new())
    $engine.InitialSilenceTimeout = [TimeSpan]::FromSeconds(6)
    $engine.EndSilenceTimeout = [TimeSpan]::FromSeconds(0.9)
    $result = $engine.Recognize([TimeSpan]::FromSeconds($Seconds))
    if ($result -and $result.Text) { [Console]::Out.Write($result.Text) }
} finally { $engine.Dispose() }
