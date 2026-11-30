# Excel, Word and PowerPoint through Office's own automation (COM).
# Called by office.py: the action is the first argument, the details arrive as JSON in TUF_ARGS.
# Prints one JSON object. Uses an Office app that is already open, or starts a hidden one.
param([Parameter(Mandatory = $true)][string]$Action)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$a = if ($env:TUF_ARGS) { $env:TUF_ARGS | ConvertFrom-Json } else { New-Object psobject }

function Get-Arg([string]$name, $default = $null) {
    $p = $a.PSObject.Properties[$name]
    if ($p -and $null -ne $p.Value -and "$($p.Value)" -ne '') { return $p.Value }
    return $default
}

function Get-OfficeApp([string]$progId) {
    try {
        return @{ App = [Runtime.InteropServices.Marshal]::GetActiveObject($progId); Started = $false }
    } catch {
        try { return @{ App = New-Object -ComObject $progId; Started = $true } }
        catch { throw "Microsoft Office ($progId) isn't available on this PC." }
    }
}

function Release($obj) {
    if ($null -ne $obj) { try { [void][Runtime.InteropServices.Marshal]::ReleaseComObject($obj) } catch {} }
}

function Write-Result($obj) { [Console]::Out.Write("TUFJSON:" + ($obj | ConvertTo-Json -Depth 6 -Compress)) }

function Same-Path([string]$one, [string]$two) {
    return [string]::Equals([IO.Path]::GetFullPath($one), [IO.Path]::GetFullPath($two), [StringComparison]::OrdinalIgnoreCase)
}

# ---------------- Excel ----------------
function Open-Workbook($xl, [string]$path, [bool]$readOnly, [bool]$create) {
    foreach ($w in $xl.Workbooks) { if (Same-Path $w.FullName $path) { return @{ Book = $w; Opened = $false; New = $false } } }
    if (Test-Path -LiteralPath $path) { return @{ Book = $xl.Workbooks.Open($path, 0, $readOnly); Opened = $true; New = $false } }
    if (-not $create) { throw "$path doesn't exist." }
    return @{ Book = $xl.Workbooks.Add(); Opened = $true; New = $true }
}

function Excel-Format([string]$path) {
    switch ([IO.Path]::GetExtension($path).ToLowerInvariant()) {
        '.xlsm' { 52 } '.xls' { 56 } '.csv' { 6 } default { 51 }
    }
}

function Excel-Read {
    $h = Get-OfficeApp 'Excel.Application'; $xl = $h.App
    $xl.DisplayAlerts = $false
    $path = Get-Arg 'path'; $book = $null
    try {
        if ($path) { $book = Open-Workbook $xl $path $true $false; $wb = $book.Book }
        else { $wb = $xl.ActiveWorkbook; if ($null -eq $wb) { throw 'No workbook is open in Excel. Give a file path.' } }
        $sheetName = Get-Arg 'sheet'
        $ws = if ($sheetName) { $wb.Worksheets.Item($sheetName) } else { $wb.ActiveSheet }
        $range = Get-Arg 'range'
        # Plain assignments: an if-expression would make PowerShell split the Range into single cells.
        if ($range) { $rng = $ws.Range($range) } else { $rng = $ws.UsedRange }
        $rows = [Math]::Min([int]$rng.Rows.Count, 200)
        $cols = [Math]::Min([int]$rng.Columns.Count, 30)
        $part = $rng.Resize($rows, $cols)
        $values = $part.Value2
        # Cells arrive row by row; read them in order so this works whatever shape PowerShell gives the array.
        $flat = New-Object System.Collections.Generic.List[object]
        if ($values -is [Array]) { foreach ($v in $values) { $flat.Add($v) } } else { $flat.Add($values) }
        $lines = New-Object System.Collections.Generic.List[string]
        for ($r = 0; $r -lt $rows; $r++) {
            $cells = for ($c = 0; $c -lt $cols; $c++) {
                $i = $r * $cols + $c
                if ($i -lt $flat.Count) { [string]$flat[$i] } else { '' }
            }
            $lines.Add((@($cells) -join "`t"))
        }
        $sheets = @(foreach ($s in $wb.Worksheets) { $s.Name })
        Write-Result @{ ok = $true; workbook = $wb.Name; sheets = $sheets; sheet = $ws.Name; address = $part.Address($false, $false);
                        total_rows = [int]$rng.Rows.Count; total_columns = [int]$rng.Columns.Count; text = ($lines -join "`n") }
    } finally {
        if ($book -and $book.Opened) { $book.Book.Close($false) }
        if ($h.Started -and $xl.Workbooks.Count -eq 0) { $xl.Quit() }
        Release $xl
    }
}

function Excel-Write {
    $h = Get-OfficeApp 'Excel.Application'; $xl = $h.App
    $xl.DisplayAlerts = $false
    $path = Get-Arg 'path'; $book = $null
    try {
        if ($path) { $book = Open-Workbook $xl $path $false $true; $wb = $book.Book }
        else { $wb = $xl.ActiveWorkbook; if ($null -eq $wb) { throw 'No workbook is open in Excel. Give a file path.' } }
        $sheetName = Get-Arg 'sheet'
        if ($sheetName) {
            $ws = $null
            foreach ($s in $wb.Worksheets) { if ($s.Name -eq $sheetName) { $ws = $s } }
            if ($null -eq $ws) {
                if ($book -and $book.New -and $wb.Worksheets.Count -ge 1 -and $wb.Worksheets.Item(1).UsedRange.Count -le 1) { $ws = $wb.Worksheets.Item(1) }
                else { $ws = $wb.Worksheets.Add([Type]::Missing, $wb.Worksheets.Item($wb.Worksheets.Count)) }
                $ws.Name = $sheetName
            }
        } else { $ws = $wb.ActiveSheet }
        $rowsIn = @($a.values)
        $rowCount = $rowsIn.Count
        $colCount = 1
        foreach ($row in $rowsIn) { $colCount = [Math]::Max($colCount, @($row).Count) }
        $grid = New-Object 'object[,]' $rowCount, $colCount
        for ($r = 0; $r -lt $rowCount; $r++) {
            $cells = @($rowsIn[$r])
            for ($c = 0; $c -lt $cells.Count; $c++) {
                $v = $cells[$c]
                if ($v -is [decimal]) { $v = [double]$v }
                $grid[$r, $c] = $v
            }
        }
        $target = $ws.Range((Get-Arg 'cell' 'A1')).Resize($rowCount, $colCount)
        $target.Formula = $grid
        if ((Get-Arg 'bold_header' $false) -eq $true) { $target.Rows.Item(1).Font.Bold = $true }
        [void]$target.Columns.AutoFit()
        $saved = ''
        if ($path) {
            if ($book.New) { $wb.SaveAs($path, (Excel-Format $path)) } else { $wb.Save() }
            $saved = $path
        }
        Write-Result @{ ok = $true; workbook = $wb.Name; sheet = $ws.Name; address = $target.Address($false, $false); saved = $saved }
    } finally {
        if ($book -and $book.Opened) { $book.Book.Close($false) }
        if ($h.Started -and $xl.Workbooks.Count -eq 0) { $xl.Quit() }
        Release $xl
    }
}

# ---------------- Word ----------------
function Open-Document($word, [string]$path, [bool]$readOnly, [bool]$create) {
    foreach ($d in $word.Documents) { if (Same-Path $d.FullName $path) { return @{ Doc = $d; Opened = $false; New = $false } } }
    if (Test-Path -LiteralPath $path) { return @{ Doc = $word.Documents.Open($path, $false, $readOnly, $false); Opened = $true; New = $false } }
    if (-not $create) { throw "$path doesn't exist." }
    return @{ Doc = $word.Documents.Add(); Opened = $true; New = $true }
}

function Word-Read {
    $h = Get-OfficeApp 'Word.Application'; $word = $h.App
    $word.DisplayAlerts = 0
    $path = Get-Arg 'path'; $book = $null
    try {
        if ($path) { $book = Open-Document $word $path $true $false; $doc = $book.Doc }
        else { if ($word.Documents.Count -eq 0) { throw 'No document is open in Word. Give a file path.' }; $doc = $word.ActiveDocument }
        $text = [string]$doc.Content.Text
        $text = $text -replace "`a", ' ' -replace "`r", "`n"
        $full = $text.Length
        if ($text.Length -gt 8000) { $text = $text.Substring(0, 8000) }
        Write-Result @{ ok = $true; document = $doc.Name; paragraphs = [int]$doc.Paragraphs.Count; characters = $full; text = $text }
    } finally {
        if ($book -and $book.Opened) { $book.Doc.Close($false) }
        if ($h.Started -and $word.Documents.Count -eq 0) { $word.Quit() }
        Release $word
    }
}

function Word-Write {
    $h = Get-OfficeApp 'Word.Application'; $word = $h.App
    $word.DisplayAlerts = 0
    $path = Get-Arg 'path'; $book = $null
    try {
        if ($path) { $book = Open-Document $word $path $false $true; $doc = $book.Doc }
        else { if ($word.Documents.Count -eq 0) { throw 'No document is open in Word. Give a file path.' }; $doc = $word.ActiveDocument }
        if ((Get-Arg 'mode' 'append') -eq 'replace') { [void]$doc.Content.Delete() }
        $doc.Activate()
        $sel = $word.Selection
        [void]$sel.EndKey(6)
        $empty = $doc.Content.Text.Trim().Length -eq 0
        if (-not $empty -and (Get-Arg 'mode' 'append') -ne 'replace') { $sel.TypeParagraph() }
        $lines = ([string](Get-Arg 'text' '')) -split "`r?`n"
        foreach ($line in $lines) {
            $style = -1; $bullet = $false; $t = $line
            if ($t -match '^### ') { $style = -4; $t = $t.Substring(4) }
            elseif ($t -match '^## ') { $style = -3; $t = $t.Substring(3) }
            elseif ($t -match '^# ') { $style = -2; $t = $t.Substring(2) }
            elseif ($t -match '^[-*] ') { $bullet = $true; $t = $t.Substring(2) }
            $sel.Style = $doc.Styles.Item($style)
            if ($bullet) { if ($sel.Range.ListFormat.ListType -eq 0) { $sel.Range.ListFormat.ApplyBulletDefault() } }
            elseif ($sel.Range.ListFormat.ListType -ne 0) { $sel.Range.ListFormat.RemoveNumbers() }
            $sel.TypeText($t)
            $sel.TypeParagraph()
        }
        $saved = ''
        if ($path) {
            if ($book.New) { $doc.SaveAs2($path, 16) } else { $doc.Save() }
            $saved = $path
        }
        Write-Result @{ ok = $true; document = $doc.Name; paragraphs = [int]$doc.Paragraphs.Count; saved = $saved }
    } finally {
        if ($book -and $book.Opened) { $book.Doc.Close($false) }
        if ($h.Started -and $word.Documents.Count -eq 0) { $word.Quit() }
        Release $word
    }
}

# ---------------- PowerPoint ----------------
function Open-Presentation($pp, [string]$path, [bool]$readOnly, [bool]$create) {
    foreach ($p in $pp.Presentations) { if (Same-Path $p.FullName $path) { return @{ Pres = $p; Opened = $false; New = $false } } }
    if (Test-Path -LiteralPath $path) { return @{ Pres = $pp.Presentations.Open($path, [int]$readOnly * -1, 0, 0); Opened = $true; New = $false } }
    if (-not $create) { throw "$path doesn't exist." }
    return @{ Pres = $pp.Presentations.Add(0); Opened = $true; New = $true }
}

function Slide-Texts($slide) {
    $title = ''; $texts = New-Object System.Collections.Generic.List[string]
    foreach ($shape in $slide.Shapes) {
        if ($shape.HasTextFrame -and $shape.TextFrame.HasText) {
            $t = ([string]$shape.TextFrame.TextRange.Text) -replace "`r", ' / '
            $isTitle = $false
            try { $isTitle = $shape.Type -eq 14 -and (@(1, 3) -contains [int]$shape.PlaceholderFormat.Type) } catch {}
            if ($isTitle -and -not $title) { $title = $t } else { $texts.Add($t) }
        }
    }
    return @{ title = $title; text = ($texts -join ' | ') }
}

function Ppt-Read {
    $h = Get-OfficeApp 'PowerPoint.Application'; $pp = $h.App
    $path = Get-Arg 'path'; $book = $null
    try {
        if ($path) { $book = Open-Presentation $pp $path $true $false; $pres = $book.Pres }
        else { if ($pp.Presentations.Count -eq 0) { throw 'No presentation is open in PowerPoint. Give a file path.' }; $pres = $pp.ActivePresentation }
        $slides = @(foreach ($s in $pres.Slides) { $x = Slide-Texts $s; @{ number = [int]$s.SlideIndex; title = $x.title; text = $x.text } })
        Write-Result @{ ok = $true; presentation = $pres.Name; count = [int]$pres.Slides.Count; slides = $slides }
    } finally {
        if ($book -and $book.Opened) { $book.Pres.Close() }
        if ($h.Started -and $pp.Presentations.Count -eq 0) { $pp.Quit() }
        Release $pp
    }
}

function Ppt-Write {
    $h = Get-OfficeApp 'PowerPoint.Application'; $pp = $h.App
    $path = Get-Arg 'path'; $book = $null
    try {
        if ($path) { $book = Open-Presentation $pp $path $false $true; $pres = $book.Pres }
        else { if ($pp.Presentations.Count -eq 0) { throw 'No presentation is open in PowerPoint. Give a file path.' }; $pres = $pp.ActivePresentation }
        $layouts = $pres.SlideMaster.CustomLayouts
        $added = 0
        foreach ($item in @($a.slides)) {
            $isFirst = $pres.Slides.Count -eq 0 -and $book -and $book.New
            $layout = if ($isFirst) { $layouts.Item(1) } else { $layouts.Item([Math]::Min(2, $layouts.Count)) }
            $slide = $pres.Slides.AddSlide($pres.Slides.Count + 1, $layout)
            $bullets = @($item.bullets | Where-Object { $_ }) -join "`r"
            if ($slide.Shapes.Count -ge 1 -and $slide.Shapes.Item(1).HasTextFrame) { $slide.Shapes.Item(1).TextFrame.TextRange.Text = [string]$item.title }
            if ($bullets -and $slide.Shapes.Count -ge 2 -and $slide.Shapes.Item(2).HasTextFrame) { $slide.Shapes.Item(2).TextFrame.TextRange.Text = $bullets }
            $added++
        }
        $saved = ''
        if ($path) {
            if ($book.New) { $pres.SaveAs($path) } else { $pres.Save() }
            $saved = $path
        }
        Write-Result @{ ok = $true; presentation = $pres.Name; added = $added; count = [int]$pres.Slides.Count; saved = $saved }
    } finally {
        if ($book -and $book.Opened) { $book.Pres.Close() }
        if ($h.Started -and $pp.Presentations.Count -eq 0) { $pp.Quit() }
        Release $pp
    }
}

# ---------------- PDF ----------------
function Save-Pdf {
    $path = [string](Get-Arg 'path'); $out = [string](Get-Arg 'output')
    switch -Regex ([IO.Path]::GetExtension($path).ToLowerInvariant()) {
        '^\.(docx?|docm|rtf)$' {
            $h = Get-OfficeApp 'Word.Application'; $word = $h.App; $word.DisplayAlerts = 0
            $book = Open-Document $word $path $true $false
            try { $book.Doc.ExportAsFixedFormat($out, 17) }
            finally { if ($book.Opened) { $book.Doc.Close($false) }; if ($h.Started -and $word.Documents.Count -eq 0) { $word.Quit() }; Release $word }
        }
        '^\.(xlsx?|xlsm|csv)$' {
            $h = Get-OfficeApp 'Excel.Application'; $xl = $h.App; $xl.DisplayAlerts = $false
            $book = Open-Workbook $xl $path $true $false
            try { $book.Book.ExportAsFixedFormat(0, $out) }
            finally { if ($book.Opened) { $book.Book.Close($false) }; if ($h.Started -and $xl.Workbooks.Count -eq 0) { $xl.Quit() }; Release $xl }
        }
        '^\.(pptx?|pptm)$' {
            $h = Get-OfficeApp 'PowerPoint.Application'; $pp = $h.App
            $book = Open-Presentation $pp $path $true $false
            try { $book.Pres.SaveCopyAs($out, 32) }
            finally { if ($book.Opened) { $book.Pres.Close() }; if ($h.Started -and $pp.Presentations.Count -eq 0) { $pp.Quit() }; Release $pp }
        }
        default { throw 'Only Word, Excel and PowerPoint files can be saved as PDF.' }
    }
    Write-Result @{ ok = $true; saved = $out }
}

try {
    switch ($Action) {
        'excel_read' { Excel-Read }
        'excel_write' { Excel-Write }
        'word_read' { Word-Read }
        'word_write' { Word-Write }
        'ppt_read' { Ppt-Read }
        'ppt_write' { Ppt-Write }
        'pdf' { Save-Pdf }
        default { throw "Unknown Office action $Action." }
    }
} catch {
    Write-Result @{ ok = $false; error = $_.Exception.Message }
    exit 1
}
