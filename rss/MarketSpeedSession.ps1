# Interactive, single-use MarketSpeed II handoff. No sign-in, keystrokes, credentials, or orders.
[CmdletBinding()]
param(
    [switch]$Open,
    [ValidateRange(0, 900)][int]$WaitSeconds = 0
)
$ErrorActionPreference = 'Stop'
$binary = Join-Path $env:LOCALAPPDATA 'MarketSpeed2\Bin\MarketSpeed2.exe'
$session = [Diagnostics.Process]::GetCurrentProcess().SessionId
$signature = Get-AuthenticodeSignature -LiteralPath $binary
if ($signature.Status -ne 'Valid' -or
    $signature.SignerCertificate.GetNameInfo('SimpleName', $false) -ne 'Rakuten Securities, Inc.') {
    throw 'Verify the official installation'
}
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes

function Get-MarketSpeedScreen {
    $apps = @(Get-Process -Name MarketSpeed2 -ErrorAction SilentlyContinue |
              Where-Object { $_.SessionId -eq $session })
    if (-not $apps) { return 'absent' }
    $main = $false
    $login = $false
    $visitor = $false
    foreach ($app in $apps) {
        if ($app.Path -ne $binary) { throw 'Unexpected application path' }
        $root = [Windows.Automation.AutomationElement]::RootElement
        $filter = [Windows.Automation.PropertyCondition]::new(
            [Windows.Automation.AutomationElement]::ProcessIdProperty, $app.Id)
        foreach ($window in $root.FindAll([Windows.Automation.TreeScope]::Children, $filter)) {
            # Only classify window headings. Never read text fields or return titles.
            try {
                $title = $window.Current.Name
                $bounds = $window.Current.BoundingRectangle
            } catch [Windows.Automation.ElementNotAvailableException] { continue }
            if ($title -match 'login|sign[- ]?in|\u30ed\u30b0\u30a4\u30f3|\u8a8d\u8a3c|\u30d1\u30b9\u30ad\u30fc') {
                $login = $true
            } elseif ($title -match 'visitor|\u30d3\u30b8\u30bf\u30fc') {
                $visitor = $true
            } elseif ($title -match 'Market\s*Speed|\u30de\u30fc\u30b1\u30c3\u30c8\u30b9\u30d4\u30fc\u30c9') {
                if ($bounds.Width -gt 600 -and $bounds.Height -gt 400) { $main = $true }
            }
        }
    }
    if ($login) { return 'login' }
    if ($visitor) { return 'visitor' }
    if ($main) { return 'main' }
    return 'unknown'
}

$opened = $false
$state = Get-MarketSpeedScreen
if ($Open -and $state -eq 'absent') {
    # The user needs the vendor's interactive sign-in window.
    Start-Process -FilePath $binary -WorkingDirectory (Split-Path -Parent $binary) -WindowStyle Normal
    $opened = $true
}
if ($WaitSeconds -gt 0 -and ($opened -or $state -ne 'absent')) {
    $watch = [Diagnostics.Stopwatch]::StartNew()
    $ready = 0
    $seen = ($state -ne 'absent')
    while ($watch.Elapsed.TotalSeconds -lt $WaitSeconds) {
        $state = Get-MarketSpeedScreen
        if ($state -eq 'absent' -and $seen) { $state = 'closed'; break }
        if ($state -ne 'absent') { $seen = $true }
        if ($state -eq 'visitor') { break }
        if ($state -eq 'main') { $ready++ } else { $ready = 0 }
        if ($ready -ge 3) { break }
        Start-Sleep -Milliseconds 1000
    }
    if ($state -eq 'main' -and $ready -lt 3) { $state = 'unknown' }
}
[pscustomobject]@{screen=$state; opened=$opened} | ConvertTo-Json -Compress
