# Read-only, one unsaved Excel instance. No user-provided formulas, paths or workbook.
[CmdletBinding(DefaultParameterSetName='Local')]
param(
    [Parameter(ParameterSetName='Lists')][switch]$Lists,
    [Parameter(ParameterSetName='Demo')][switch]$Demo
)
$ErrorActionPreference = 'Stop'
$report = [ordered]@{ screen = 'unknown'; excel = 'idle'; addin = 'idle'; quote = 'idle'
                       orders = 'idle'; fills = 'idle'; holdings = 'idle'; check = 'incomplete' }
$owned = $false
$book = $null
$excel = $null
function Get-VerifiedScreen {
    $result = & (Join-Path $PSScriptRoot 'MarketSpeedSession.ps1') | ConvertFrom-Json
    return $result.screen
}
try {
    $report.screen = Get-VerifiedScreen
    if ($report.screen -notin 'main','login') { return }
    if (Get-Process -Name EXCEL -ErrorAction SilentlyContinue) { $report.excel = 'busy'; return }
    $excel = New-Object -ComObject Excel.Application
    if ($excel.Visible -or $excel.Workbooks.Count -ne 0) { $report.excel = 'busy'; return }
    $owned = $true
    $excel.EnableEvents = $false
    $excel.DisplayAlerts = $false
    $excel.AutomationSecurity = 3
    $book = $excel.Workbooks.Add(-4167)
    $report.excel = 'ok'
    $report.addin = 'unavailable'
    $base = Join-Path $env:LOCALAPPDATA 'MarketSpeed2\Bin\rss'
    $plugin = $null
    foreach ($addin in $excel.AddIns) {
        if ($addin.Installed -and $addin.Name -match '^MarketSpeed2_RSS_(32|64)bit\.xll$' -and
            $addin.FullName -eq (Join-Path $base $addin.Name)) {
            $plugin = $addin.FullName
            break
        }
    }
    if (-not $plugin) { return }
    $signature = Get-AuthenticodeSignature -LiteralPath $plugin
    if ($signature.Status -ne 'Valid' -or
        $signature.SignerCertificate.GetNameInfo('SimpleName', $false) -ne 'Rakuten Securities, Inc.') { return }
    if (-not $excel.RegisterXLL($plugin)) { return }
    $report.addin = 'loaded'
    if (-not $Demo) {
        if (-not $Lists -or $report.screen -ne 'main') { return }
        if ((Get-VerifiedScreen) -ne 'main') { $report.check = 'session_changed'; return }
        # Verify a public reference code before touching any inquiry lists.
        $public = $book.Worksheets.Item(1)
        $public.Cells.Item(1,1).Formula = '=RssMarket("1306.T","銘柄コード")'
        $report.quote = 'unconfirmed'
        for ($n=0; $n -lt 24; $n++) {
            Start-Sleep -Milliseconds 500
            if ([string]$public.Cells.Item(1,1).Value2 -match '^1306(0)?(\.T)?$') {
                $report.quote = 'received'
                break
            }
        }
        if ($report.quote -ne 'received' -or (Get-VerifiedScreen) -ne 'main') { return }
    }
    # Only quantity fields. No account numbers, security names, prices, IDs or raw output.
    $spec = [ordered]@{
        orders   = @('注文数量','約定数量','=RssOrderList($A$2:$B$2,0,1)')
        fills    = @('約定数量','売買','=RssExecutionList($A$2:$B$2,1)')
        holdings = @('保有数量','発注数量','=RssPositionList($A$2:$B$2)')
    }
    $sheets = @{}
    foreach ($key in $spec.Keys) {
        $sheet = $book.Worksheets.Add()
        $sheets[$key] = $sheet
        $sheet.Cells.Item(2,1).Value2 = $spec[$key][0]
        $sheet.Cells.Item(2,2).Value2 = $spec[$key][1]
        if ($Demo) {
            # Fixed, fictional worksheet entries only. No RSS functions called in demo mode.
            $sheet.Cells.Item(1,1).Value2 = '配信中'
            $sheet.Cells.Item(3,1).Value2 = [double]100
            if ($key -eq 'fills') { $sheet.Cells.Item(3,2).Value2 = '買付' }
            else { $sheet.Cells.Item(3,2).Value2 = [double]100 }
        } else {
            $sheet.Cells.Item(1,1).Formula = $spec[$key][2]
        }
    }
    $last = ''
    $same = 0
    for ($n=0; $n -lt 30; $n++) {
        Start-Sleep -Milliseconds 500
        $sample = ''
        foreach ($key in $spec.Keys) {
            $sheet = $sheets[$key]
            $status = [string]$sheet.Cells.Item(1,1).Value2
            $value = [string]$sheet.Cells.Item(3,1).Value2
            $state = 'unconfirmed'
            if ($status -match 'エラー|失敗|切断|未接続|未ログイン|接続待|#(VALUE|NAME|REF|N/A)') {
                $state = 'unavailable'
            } elseif ($status -match '該当(する)?データ(が)?(ありませ|なし)|該当(する)?情報(が)?(ありませ|なし)') {
                if (-not $value -or $value -match '^-{3,}$') { $state = 'no_match' }
            } elseif ($status -match '配信中|受信中|取得完了|表示中') {
                if ($value -match '^[0-9]+$') { $state = 'rows' }
                elseif ($value -match '^-{3,}$') { $state = 'end_marker' }
                else { $state = 'stream_only' }
            } elseif ($value -match '^[0-9]+$') { $state = 'row_unconfirmed' }
            elseif ($value -match '^-{3,}$') { $state = 'marker_unconfirmed' }
            $report[$key] = $state
            $sample += $state + '|'
        }
        if ($sample -ceq $last) { $same++ } else { $same = 0 }
        $last = $sample
        if ($same -ge 3 -and $sample -notmatch 'unconfirmed|unavailable|stream_only') {
            if ($Demo) {
                if ($sample -ceq 'rows|rows|rows|' -and
                    $sheets.orders.Cells.Item(3,2).Value2 -eq $sheets.fills.Cells.Item(3,1).Value2 -and
                    $sheets.fills.Cells.Item(3,1).Value2 -eq $sheets.holdings.Cells.Item(3,1).Value2) {
                    $report.check = 'fictional_only'
                }
            } elseif ((Get-VerifiedScreen) -eq 'main' -and
                [string]$public.Cells.Item(1,1).Value2 -match '^1306(0)?(\.T)?$') {
                $report.check = 'responses_only'
            }
            break
        }
    }
} catch {
    $report.check = 'error'
} finally {
    try { if ($book) { $book.Close($false) } } catch { $report.check = 'close_error' }
    try { if ($owned) { $excel.Quit() } } catch { $report.check = 'close_error' }
    $report | ConvertTo-Json -Compress
}
