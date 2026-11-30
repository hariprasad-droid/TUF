# Lists the clickable and typeable parts of one window with Windows UI Automation.
# Read-only: it reports names and positions and never presses anything.
param([long]$Handle = 0, [int]$Max = 70)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
Add-Type -Namespace TufUia -Name Native -MemberDefinition @'
[DllImport("user32.dll")] public static extern bool SetProcessDpiAwarenessContext(IntPtr value);
[DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
'@
try { $null = [TufUia.Native]::SetProcessDpiAwarenessContext([IntPtr](-4)) } catch {}
Add-Type -AssemblyName UIAutomationClient, UIAutomationTypes

$AE = [System.Windows.Automation.AutomationElement]
$CT = [System.Windows.Automation.ControlType]
$hwnd = if ($Handle -ne 0) { [IntPtr]$Handle } else { [TufUia.Native]::GetForegroundWindow() }
$root = $AE::FromHandle($hwnd)

$types = @($CT::Button, $CT::SplitButton, $CT::MenuItem, $CT::Edit, $CT::Document, $CT::Hyperlink,
           $CT::ListItem, $CT::TabItem, $CT::CheckBox, $CT::RadioButton, $CT::ComboBox, $CT::TreeItem,
           $CT::DataItem, $CT::Slider)
$conditions = foreach ($t in $types) { [System.Windows.Automation.PropertyCondition]::new($AE::ControlTypeProperty, $t) }
$any = [System.Windows.Automation.OrCondition]::new([System.Windows.Automation.Condition[]]$conditions)
$found = $root.FindAll([System.Windows.Automation.TreeScope]::Descendants, $any)

$items = [System.Collections.Generic.List[object]]::new()
foreach ($element in $found) {
    try {
        $c = $element.Current
        if ($c.IsOffscreen) { continue }
        $r = $c.BoundingRectangle
        if ($r.IsEmpty -or $r.Width -lt 3 -or $r.Height -lt 3) { continue }
        $type = $c.ControlType.ProgrammaticName -replace '^ControlType\.', ''
        $name = [string]$c.Name
        if (-not $name) { $name = [string]$c.HelpText }
        if (-not $name -and $type -notin @('Edit', 'Document', 'ComboBox')) { continue }
        if ($name.Length -gt 80) { $name = $name.Substring(0, 80) }
        $items.Add([ordered]@{
            type    = $type
            name    = $name
            x       = [int]($r.X + $r.Width / 2)
            y       = [int]($r.Y + $r.Height / 2)
            enabled = [bool]$c.IsEnabled
        })
        if ($items.Count -ge $Max) { break }
    } catch { continue }
}
$result = [ordered]@{ window = [string]$root.Current.Name; elements = $items.ToArray() }
$result | ConvertTo-Json -Depth 4 -Compress
