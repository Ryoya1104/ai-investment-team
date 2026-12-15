# Request only historical charts in a dedicated, unsaved workbook.
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Codes,
    [Parameter(Mandatory)][string]$Day,
    [Parameter(Mandatory)][string]$OutputPath
)
$ErrorActionPreference = 'Stop'
$symbols = $Codes.Split(',')
if ($symbols.Count -ne 31 -or ($symbols | Sort-Object -Unique).Count -ne 31 -or
    ($symbols | Where-Object { $_ -cnotmatch '^[A-Z0-9]{4}0$' }) -or
    $symbols -notcontains '13060' -or (Test-Path -LiteralPath $OutputPath)) {
    throw 'Invalid scope or output already exists'
}
$now = [DateTimeOffset]::UtcNow.ToOffset([TimeSpan]::FromHours(9))
if ($now.ToString('yyyy-MM-dd') -ne $Day -or $now.Hour -lt 16 -or [int]$now.DayOfWeek -in 0,6) {
    throw 'Outside the collection window'
}
if (-not (Get-Process -Name MarketSpeed2 -ErrorAction SilentlyContinue)) {
    throw 'MarketSpeed II is unavailable. No login attempted.'
}
$excel = $null
$book = $null
$owned = $false
try {
    $excel = New-Object -ComObject Excel.Application
    if ($excel.Visible -or $excel.Workbooks.Count -ne 0) { throw 'Expected a new Excel process' }
    $owned = $true
    $excel.DisplayAlerts = $false
    $excel.EnableEvents = $false
    $book = $excel.Workbooks.Add(-4167)
    $sheet = $book.Worksheets.Item(1)
    $plugin = $null
    $install = Join-Path $HOME 'AppData\Local\MarketSpeed2\Bin\rss'
    foreach ($addin in $excel.AddIns) {
        if ($addin.Name -match '^MarketSpeed2_RSS_(32|64)bit\.xll$' -and
            $addin.FullName -eq (Join-Path $install $addin.Name) -and $addin.Installed) {
            $plugin = $addin.FullName
            break
        }
    }
    if (-not $plugin -or -not $excel.RegisterXLL($plugin)) { throw 'RSS add-in is unavailable' }
    $headers = @(
        (-join [char[]](26085,20184)), (-join [char[]](22987,20516)),
        (-join [char[]](39640,20516)), (-join [char[]](23433,20516)),
        (-join [char[]](32066,20516)), (-join [char[]](20986,26469,39640))
    )
    for ($i = 0; $i -lt $symbols.Count; $i++) {
        $col = 1 + 7 * $i
        for ($k = 0; $k -lt 6; $k++) { $sheet.Cells.Item(2, ($col + $k)).Value2 = $headers[$k] }
        $addr = $sheet.Range($sheet.Cells.Item(2,$col), $sheet.Cells.Item(2,($col+5))).Address($false,$false)
        $sheet.Cells.Item(1,$col).Formula = '=RssChart(' + $addr + ',"' + $symbols[$i].Substring(0,4) + '.T","D",90)'
    }
    $watch = [Diagnostics.Stopwatch]::StartNew()
    $culture = [Globalization.CultureInfo]::InvariantCulture
    $prior = $null
    while ($watch.Elapsed.TotalSeconds -lt 85) {
        Start-Sleep -Seconds 2
        $grid = $sheet.Range('A3:HH92').Value2
        $lines = [Collections.Generic.List[string]]::new()
        $lines.Add('date,code,open,high,low,close,volume')
        $ready = $true
        for ($i = 0; $i -lt $symbols.Count; $i++) {
            $col = 1 + 7 * $i
            if (([string]$grid[90,$col]).Replace('/','-') -ne $Day) { $ready = $false; break }
            for ($j = 1; $j -le 90; $j++) {
                $d = ([string]$grid[$j,$col]).Replace('/','-')
                $fields = @($d,$symbols[$i])
                for ($k = 1; $k -lt 6; $k++) {
                    $v = $grid[$j,($col+$k)]
                    if ($v -isnot [double] -or $v -le 0) { $ready = $false; break }
                    $fields += $v.ToString('R',$culture)
                }
                if (-not $ready) { break }
                $lines.Add(($fields -join ','))
            }
            if (-not $ready) { break }
        }
        if (-not $ready) { $prior = $null; continue }
        $body = $lines -join [Environment]::NewLine
        if ($body -ceq $prior) {
            $file = [IO.File]::Open($OutputPath, 'CreateNew', 'Write', 'None')
            try {
                $bytes = [Text.Encoding]::UTF8.GetBytes($body)
                $file.Write($bytes,0,$bytes.Length)
            } finally { $file.Dispose() }
            return
        }
        $prior = $body
    }
    throw 'No complete stable RSS response'
} finally {
    try { if ($book) { $book.Close($false) } }
    finally { if ($owned) { $excel.Quit() } }
}
