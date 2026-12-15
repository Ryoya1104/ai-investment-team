' ============================================================
' AUTOVEST 毎日の株価取得マクロ（楽天マーケットスピードII RSS 用）
'
' 使い方は docs/RSS_SETUP_GUIDE.md を参照。
' このファイルは「インポート」ではなく、全文をコピーして VBA の標準モジュールに貼り付ける
' （日本語の文字化けを避けるため）。
'
' 入口（ボタンに割り当てるマクロ）
'   SetupSheets    … 最初に1回。「設定」「作業」シートを作る
'   TestThree      … 実機確認用。3銘柄だけ取り、作業シートに結果を残す（送信しない）
'   Backfill       … 最初に1回。全銘柄の過去の日足をまとめて取る（途中で止めても続きから再開）
'   DailyRun       … 毎日 15:30 以降に1回。全銘柄の当日分を取り、CSV にして端末に保存する
'
' 【未確認】RSS 関数の書き方・項目名・出力の形は、楽天の資料を直接読めていない。
' 違っていたら、コードではなく「設定」シートの値を直す。
' ============================================================
Option Explicit

Private Const CFG_SHEET As String = "設定"
Private Const WORK_SHEET As String = "作業"

' ---------- 設定 ----------

Public Sub SetupSheets()
    Dim ws As Worksheet
    If SheetExists(CFG_SHEET) Then
        MsgBox "「設定」シートはもうあります。作り直す場合は、シートを削除してからもう一度実行してください。", vbInformation
        Exit Sub
    End If
    Set ws = ThisWorkbook.Worksheets.Add(Before:=ThisWorkbook.Worksheets(1))
    ws.Name = CFG_SHEET
    Dim r As Long: r = 1
    ws.Range("A1:C1").Value = Array("項目", "値", "説明")
    AddRow ws, r, "データフォルダ", "C:\autovest-data", "日足のローカル保存先"
    AddRow ws, r, "GitHubに送る", "いいえ", "ローカルで利用。外部保存の条件を確認するまでは変更しない"
    AddRow ws, r, "一度に取る銘柄数", "200", "RssMarket を一度に並べる銘柄数（仮）。上限に当たるなら減らす"
    AddRow ws, r, "待つ秒数の上限", "60", "1回分の RSS の値がそろうのを待つ最大の秒数（仮）"
    AddRow ws, r, "まとめ取りの本数", "150", "Backfill で1銘柄あたり取る日足の本数（仮。75日線＋余裕）"
    AddRow ws, r, "一度に取るチャート数", "10", "Backfill で一度に並べる銘柄数（仮）"
    AddRow ws, r, "チャートの列幅", "12", "1銘柄のチャートに使う列数（出力より広くする）"
    AddRow ws, r, "銘柄コードの後ろ", ".T", "東証を表す記号【未確認】"
    AddRow ws, r, "市況の式", "=RssMarket(""{code}"",""{field}"")", "{code} と {field} を置き換えて使う【未確認】"
    AddRow ws, r, "チャートの式", "=RssChart(,""{code}"",""D"",{n})", "{code} と {n} を置き換えて使う【未確認】"
    AddRow ws, r, "項目_始値", "始値", "RssMarket の項目名【未確認】"
    AddRow ws, r, "項目_高値", "高値", ""
    AddRow ws, r, "項目_安値", "安値", ""
    AddRow ws, r, "項目_終値", "現在値", "引け後の現在値＝終値とみなす"
    AddRow ws, r, "項目_出来高", "出来高", ""
    AddRow ws, r, "項目_売買代金", "売買代金", "単位（円か千円か）は実機で確認"
    AddRow ws, r, "項目_前日終値", "前日終値", "分割の見つけ出しに使う"
    AddRow ws, r, "見出し_日付", "日付", "RssChart の出力の見出し【未確認】"
    AddRow ws, r, "見出し_始値", "始値", ""
    AddRow ws, r, "見出し_高値", "高値", ""
    AddRow ws, r, "見出し_安値", "安値", ""
    AddRow ws, r, "見出し_終値", "終値", ""
    AddRow ws, r, "見出し_出来高", "出来高", ""
    AddRow ws, r, "銘柄一覧のURL", "https://www.jpx.co.jp/markets/statistics-equities/misc/tvdivq0000001vg2-att/data_j.xls", "JPX の上場銘柄一覧（無料・公開）"
    AddRow ws, r, "銘柄一覧を取り直す日数", "30", "これより古ければ取り直す"
    AddRow ws, r, "まとめ取りの進み", "0", "Backfill の途中経過（自動で書き換わる）"
    ws.Columns("A:C").AutoFit
    If Not SheetExists(WORK_SHEET) Then
        ThisWorkbook.Worksheets.Add(After:=ws).Name = WORK_SHEET
    End If
    MsgBox "「設定」と「作業」シートを作りました。データフォルダの場所を確かめてください。", vbInformation
End Sub

Private Sub AddRow(ByVal ws As Worksheet, ByRef r As Long, ByVal k As String, ByVal v As String, ByVal note As String)
    r = r + 1
    ws.Cells(r, 1).Value = k
    ws.Cells(r, 2).NumberFormat = "@"
    ws.Cells(r, 2).Value = v
    ws.Cells(r, 3).Value = note
End Sub

Private Function SheetExists(ByVal name As String) As Boolean
    Dim ws As Worksheet
    For Each ws In ThisWorkbook.Worksheets
        If ws.Name = name Then SheetExists = True: Exit Function
    Next ws
End Function

Private Function Cfg(ByVal key As String) As String
    Dim ws As Worksheet, r As Range
    Set ws = ThisWorkbook.Worksheets(CFG_SHEET)
    Set r = ws.Columns(1).Find(What:=key, LookIn:=xlValues, LookAt:=xlWhole)
    If r Is Nothing Then Err.Raise vbObjectError + 1, , "設定シートに「" & key & "」がありません"
    Cfg = CStr(r.Offset(0, 1).Value)
End Function

Private Sub SetCfg(ByVal key As String, ByVal v As String)
    Dim r As Range
    Set r = ThisWorkbook.Worksheets(CFG_SHEET).Columns(1).Find(What:=key, LookIn:=xlValues, LookAt:=xlWhole)
    If Not r Is Nothing Then r.Offset(0, 1).Value = v
End Sub

Private Function DataDir() As String
    DataDir = Cfg("データフォルダ")
    If Right$(DataDir, 1) = "\" Then DataDir = Left$(DataDir, Len(DataDir) - 1)
End Function

' ---------- 入口 ----------

Public Sub TestThree()
    ' 3銘柄（トヨタ、ソニーG、三菱UFJ）だけ取り、結果を表示する。送信しない。
    On Error GoTo Fail
    Dim csv As String, ok As Long, failed As String
    csv = FetchMarket(Array("7203", "6758", "8306"), Format$(Date, "yyyy-mm-dd"), ok, False)
    MsgBox "市況（当日分）：3銘柄中 " & ok & " 銘柄の終値が取れました。" & vbCrLf & vbCrLf & csv, vbInformation
    csv = FetchCharts(Array("7203"), 5, ok, failed, False)
    MsgBox "チャート（過去の日足5本）：" & vbCrLf & vbCrLf & csv & vbCrLf & _
           "式は作業シートに残しています。値がおかしければ、設定シートの式や項目名を直してください。", vbInformation
    Exit Sub
Fail:
    MsgBox "止まりました：" & Err.Description, vbExclamation
End Sub

Public Sub DailyRun()
    On Error GoTo Fail
    Dim t0 As Date: t0 = Now
    Dim today As String: today = Format$(Date, "yyyy-mm-dd")
    If Weekday(Date, vbMonday) > 5 Then
        MsgBox "今日は土日なので取りません。", vbInformation: Exit Sub
    End If
    If Time < TimeSerial(15, 30, 0) Then
        MsgBox "引け前は保存しません。", vbInformation: Exit Sub
    End If
    CheckDataDir
    If SendEnabled() Then GitOrFail "pull --rebase --autostash --quiet", "GitHub から最新を受け取れませんでした"

    EnsureCodes
    Dim codes As Variant: codes = LoadCodes()

    ' クラウドから「取り直し依頼」があれば、その銘柄の過去の日足を取り直す
    Dim req As String, reqCodes As Variant, ok As Long, failed As String, msgExtra As String
    req = DataDir() & "\requests\refetch.txt"
    If Dir(req) <> "" Then
        reqCodes = ReadLines(req)
        If UBound(reqCodes) >= 0 Then
            ok = FetchChartsToFiles(reqCodes, today & "_" & Format$(Now, "hhnn") & "_refetch", failed)
            msgExtra = vbCrLf & "取り直し依頼 " & (UBound(reqCodes) + 1) & " 銘柄のうち " & ok & " 銘柄を取り直しました。"
        End If
        If failed = "" Then
            Kill req
        Else
            WriteUtf8 req, failed   ' 取れなかった銘柄だけ残し、次の日にもう一度取る
        End If
    End If

    Dim csv As String
    csv = FetchMarket(codes, today, ok, True)
    If ok < (UBound(codes) + 1) * 0.9 Then Err.Raise vbObjectError + 10, , "当日の有効行が9割未満です。保存せず停止しました。"
    EnsureFolder DataDir() & "\daily"
    WriteUtf8 DataDir() & "\daily\" & today & ".csv", csv

    Dim sent As String: sent = "（設定により送信していません）"
    If SendEnabled() Then
        CommitAndPush "daily " & today
        sent = "GitHub に送りました。"
    End If
    Application.StatusBar = False
    MsgBox "完了：" & (UBound(codes) + 1) & " 銘柄中 " & ok & " 銘柄の終値が取れました。" & msgExtra & vbCrLf & _
           sent & vbCrLf & "かかった時間：" & Format$(Elapsed(t0) / 60, "0.0") & " 分", vbInformation
    Exit Sub
Fail:
    Application.StatusBar = False
    MsgBox "止まりました：" & Err.Description & vbCrLf & "（記録：" & GitLog() & "）", vbExclamation
End Sub

Public Sub Backfill()
    ' 全銘柄の過去の日足をまとめて取る。一度に「一度に取るチャート数」ずつ、別々のファイルに書く。
    ' 途中で止めても（Esc キー →「終了」）、設定シートの「まとめ取りの進み」から続きを取る。
    On Error GoTo Fail
    CheckDataDir
    If SendEnabled() Then GitOrFail "pull --rebase --autostash --quiet", "GitHub から最新を受け取れませんでした"
    EnsureCodes
    Dim codes As Variant: codes = LoadCodes()
    Dim n As Long: n = UBound(codes) + 1
    Dim start As Long: start = CLng(Cfg("まとめ取りの進み"))
    Dim failed As String, ok As Long
    If start > 0 And start < n Then
        If MsgBox("前回の続き（" & start & " 銘柄目から）を取りますか？" & vbCrLf & "「いいえ」なら最初から取ります。", _
                  vbYesNo + vbQuestion) = vbNo Then start = 0
    Else
        start = 0
    End If
    ok = FetchChartsToFiles(codes, Format$(Date, "yyyy-mm-dd") & "_" & Format$(Now, "hhnn"), failed, start, True)
    SetCfg "まとめ取りの進み", "0"
    If failed <> "" Then
        EnsureFolder DataDir() & "\requests"
        WriteUtf8 DataDir() & "\requests\refetch.txt", failed  ' 取れなかった銘柄は、次の DailyRun で取り直す
    End If
    If SendEnabled() Then CommitAndPush "backfill " & Format$(Now, "yyyy-mm-dd hhnn")
    Application.StatusBar = False
    MsgBox "まとめ取りが終わりました（" & ok & " 銘柄）。" & IIf(failed <> "", vbCrLf & "取れなかった銘柄は次の DailyRun で取り直します。", ""), vbInformation
    Exit Sub
Fail:
    Application.StatusBar = False
    MsgBox "止まりました：" & Err.Description & vbCrLf & "もう一度 Backfill を実行すると続きから取ります。", vbExclamation
End Sub

' ---------- RSS から取る ----------

Private Function FetchMarket(ByVal codes As Variant, ByVal dayStr As String, ByRef ok As Long, ByVal clearAfter As Boolean) As String
    ' 全銘柄の当日分を、一度に「一度に取る銘柄数」ずつ RssMarket で取り、CSV の文字列にする。
    Dim ws As Worksheet: Set ws = ThisWorkbook.Worksheets(WORK_SHEET)
    Dim fields As Variant
    fields = Array(Cfg("項目_始値"), Cfg("項目_高値"), Cfg("項目_安値"), Cfg("項目_終値"), _
                   Cfg("項目_出来高"), Cfg("項目_売買代金"), Cfg("項目_前日終値"), "現在日付")
    Dim tmpl As String: tmpl = Cfg("市況の式")
    Dim suffix As String: suffix = Cfg("銘柄コードの後ろ")
    Dim per As Long: per = CLng(Cfg("一度に取る銘柄数"))
    If per < 1 Or per > 500 Then Err.Raise vbObjectError + 11, , "市況の同時取得数は1～500にしてください"
    Dim maxSec As Double: maxSec = CDbl(Cfg("待つ秒数の上限"))
    Dim n As Long: n = UBound(codes) + 1
    Dim out As String, i As Long, j As Long, k As Long, m As Long
    Dim f() As Variant, v As Variant, rng As Range, ln As String
    out = "date,code,open,high,low,close,volume,value,prev_close,source_date" & vbLf
    ok = 0
    For i = 0 To n - 1 Step per
        m = WorksheetFunction.Min(per, n - i)
        ReDim f(1 To m, 1 To UBound(fields) + 1)
        For j = 1 To m
            For k = 0 To UBound(fields)
                f(j, k + 1) = Replace(Replace(tmpl, "{code}", codes(i + j - 1) & suffix), "{field}", fields(k))
            Next k
        Next j
        ws.Cells.Clear
        Set rng = ws.Range(ws.Cells(1, 1), ws.Cells(m, UBound(fields) + 1))
        rng.Formula = f
        Application.StatusBar = "当日分を取得中 " & i & " / " & n
        WaitForRss rng, maxSec, rng.Cells.Count
        v = rng.Value2
        For j = 1 To m
            ln = dayStr & "," & codes(i + j - 1)
            Dim sourceDay As String
            sourceDay = DateText(v(j, UBound(fields) + 1))
            If sourceDay = dayStr Then
                For k = 1 To UBound(fields)
                    ln = ln & "," & NumText(v(j, k))
                Next k
                If NumText(v(j, 1)) <> "" And NumText(v(j, 2)) <> "" And NumText(v(j, 3)) <> "" _
                   And NumText(v(j, 4)) <> "" Then ok = ok + 1
            Else
                ln = ln & String$(UBound(fields), ",")
            End If
            ln = ln & "," & sourceDay
            out = out & ln & vbLf
        Next j
    Next i
    If clearAfter Then ws.Cells.Clear
    FetchMarket = out
End Function

Private Function FetchChartsToFiles(ByVal codes As Variant, ByVal tag As String, ByRef failed As String, _
                                    Optional ByVal start As Long = 0, Optional ByVal saveProgress As Boolean = False) As Long
    ' 銘柄を「一度に取るチャート数」ずつに分けて取り、backfill\<tag>_p0001.csv … に書く。取れた銘柄数を返す。
    Dim n As Long: n = UBound(codes) + 1
    Dim per As Long: per = CLng(Cfg("一度に取るチャート数"))
    Dim bars As Long: bars = CLng(Cfg("まとめ取りの本数"))
    Dim i As Long, j As Long, batch() As String, ok As Long, f As String
    EnsureFolder DataDir() & "\backfill"
    For i = start To n - 1 Step per
        ReDim batch(0 To WorksheetFunction.Min(per, n - i) - 1)
        For j = 0 To UBound(batch): batch(j) = codes(i + j): Next j
        Application.StatusBar = "過去の日足を取得中 " & i & " / " & n
        WriteUtf8 DataDir() & "\backfill\" & tag & "_p" & Format$(i \ per + 1, "0000") & ".csv", _
                  FetchCharts(batch, bars, ok, f, True)
        FetchChartsToFiles = FetchChartsToFiles + ok
        failed = failed & f
        If saveProgress Then SetCfg "まとめ取りの進み", CStr(i + per)
        DoEvents
    Next i
End Function

Private Function FetchCharts(ByVal codes As Variant, ByVal bars As Long, ByRef ok As Long, ByRef failed As String, _
                             ByVal clearAfter As Boolean) As String
    ' 複数銘柄の RssChart を横に並べて置き、見出しを探して日足を読み取り、CSV の文字列にする。
    ' 取れなかった銘柄は failed に1行ずつ足す。
    ' 15:30 より前は今日の足がまだ確定していないので書かない（毎日の分を優先させるため）。
    Dim ws As Worksheet: Set ws = ThisWorkbook.Worksheets(WORK_SHEET)
    Dim tmpl As String: tmpl = Cfg("チャートの式")
    Dim suffix As String: suffix = Cfg("銘柄コードの後ろ")
    Dim w As Long: w = CLng(Cfg("チャートの列幅"))
    Dim heads As Variant
    heads = Array(Cfg("見出し_日付"), Cfg("見出し_始値"), Cfg("見出し_高値"), Cfg("見出し_安値"), _
                  Cfg("見出し_終値"), Cfg("見出し_出来高"))
    Dim skipDay As String
    If Time < TimeSerial(15, 30, 0) Then skipDay = Format$(Date, "yyyy-mm-dd")
    Dim j As Long, k As Long, r As Long, hr As Long, col() As Long, block As Range, v As Variant
    Dim out As String, ln As String, dt As String, found As Boolean, nRows As Long
    out = "date,code,open,high,low,close,volume" & vbLf
    ok = 0: failed = ""
    ws.Cells.Clear
    For j = 0 To UBound(codes)
        SetFormula ws.Cells(1, j * w + 1), Replace(Replace(tmpl, "{code}", codes(j) & suffix), "{n}", CStr(bars))
    Next j
    Set block = ws.Range(ws.Cells(1, 1), ws.Cells(bars + 5, (UBound(codes) + 1) * w))
    ' 1銘柄あたり、見出しと日足で「本数×6」より多くのセルが埋まる見込み
    WaitForRss block, CDbl(Cfg("待つ秒数の上限")), (UBound(codes) + 1) * bars * 6
    For j = 0 To UBound(codes)
        v = ws.Range(ws.Cells(1, j * w + 1), ws.Cells(bars + 5, j * w + w)).Value2
        ' 見出しの行と列を探す（上から5行の中）
        ReDim col(0 To UBound(heads))
        found = False
        For hr = 1 To 5
            For k = 0 To UBound(heads): col(k) = 0: Next k
            For r = 1 To w
                For k = 0 To UBound(heads)
                    If CellText(v(hr, r)) = heads(k) And col(k) = 0 Then col(k) = r
                Next k
            Next r
            found = True
            For k = 0 To UBound(heads)
                If col(k) = 0 Then found = False
            Next k
            If found Then Exit For
        Next hr
        nRows = 0
        If found Then
            For r = hr + 1 To UBound(v, 1)
                dt = DateText(v(r, col(0)))
                If dt <> "" And dt <> skipDay Then
                    ln = dt & "," & codes(j)
                    For k = 1 To UBound(heads)
                        ln = ln & "," & NumText(v(r, col(k)))
                    Next k
                    out = out & ln & vbLf
                    nRows = nRows + 1
                End If
            Next r
        End If
        If nRows > 0 Then ok = ok + 1 Else failed = failed & codes(j) & vbLf
    Next j
    If clearAfter Then ws.Cells.Clear
    FetchCharts = out
End Function

Private Sub SetFormula(ByVal cell As Object, ByVal f As String)
    ' 表をはみ出して返す式（スピル）は Formula2 で置く。古い Excel には Formula2 がないので Formula で置く。
    ' （Object 型と CallByName にしているのは、Formula2 がない Excel でもコンパイルできるようにするため）
    On Error Resume Next
    CallByName cell, "Formula2", VbLet, f
    If Err.Number <> 0 Then Err.Clear: cell.Formula = f
    On Error GoTo 0
End Sub

Private Sub WaitForRss(ByVal rng As Range, ByVal maxSec As Double, ByVal expectCells As Long)
    ' 値がそろうまで待つ。
    ' 抜ける条件：①式のセルがすべて埋まり、埋まったセルの数が前回から変わらない
    '             ②埋まったセルが見込みの半分以上あり、3回続けて数が変わらない
    '             ③上限の秒数を過ぎた
    ' 【未確認】RSS が取得中に何を表示するかは実機で確かめる。
    Dim t0 As Date, filled As Long, prev As Long, stable As Long
    t0 = Now: prev = -1
    Do
        Pause 1
        filled = WorksheetFunction.CountA(rng) - ErrorCount(rng)
        If filled = prev Then stable = stable + 1 Else stable = 0
        If PendingCount(rng) = 0 And stable >= 1 Then Exit Do
        If filled * 2 >= expectCells And stable >= 3 Then Exit Do
        prev = filled
    Loop While Elapsed(t0) < maxSec
End Sub

Private Function ErrorCount(ByVal rng As Range) As Long
    On Error Resume Next
    ErrorCount = rng.SpecialCells(xlCellTypeFormulas, xlErrors).Count  ' 該当なしのときはエラーになり 0 のまま
    On Error GoTo 0
End Function

Private Function PendingCount(ByVal rng As Range) As Long
    ' 式を置いたセルのうち、まだ空か、エラーのものの数
    Dim cell As Range
    For Each cell In rng.Cells
        If cell.HasFormula Then
            If IsError(cell.Value2) Then
                PendingCount = PendingCount + 1
            ElseIf IsEmpty(cell.Value2) Or CStr(cell.Value2) = "" Then
                PendingCount = PendingCount + 1
            End If
        End If
    Next cell
End Function

Private Function Elapsed(ByVal t0 As Date) As Double
    ' 経過秒数（日付をまたいでも正しく数える）
    Elapsed = (Now - t0) * 86400#
End Function

Private Sub Pause(ByVal sec As Double)
    Dim t As Date: t = Now
    Do While Elapsed(t) < sec
        DoEvents
    Loop
End Sub

' ---------- 値の変換 ----------

Private Function CellText(ByVal x As Variant) As String
    If IsError(x) Then CellText = "#ERR" Else CellText = CStr(x)
End Function

Private Function NumText(ByVal x As Variant) As String
    ' 数値なら「1234.5」の形の文字にする。数値でなければ空にする（売買なし・取得できなかった）。
    If IsError(x) Or IsEmpty(x) Then Exit Function
    If VarType(x) = vbString Then
        If Not IsNumeric(x) Then Exit Function
        x = CDbl(Replace(x, ",", ""))
    End If
    If Not IsNumeric(x) Then Exit Function
    NumText = Trim$(Str$(CDbl(x)))  ' Str$ は地域の設定によらず小数点を「.」にする
    If InStr(NumText, "E") > 0 Then NumText = Format$(CDbl(x), "0.#####")
End Function

Private Function DateText(ByVal x As Variant) As String
    If IsError(x) Or IsEmpty(x) Then Exit Function
    If VarType(x) = vbDouble Then
        If x > 20000 And x < 80000 Then DateText = Format$(CDate(x), "yyyy-mm-dd")
    ElseIf IsDate(x) Then
        DateText = Format$(CDate(x), "yyyy-mm-dd")
    End If
End Function

' ---------- 銘柄一覧 ----------

Private Sub EnsureCodes()
    ' JPX の上場銘柄一覧を、なければ、または古ければ取り直して meta\codes.csv にする。
    Dim p As String: p = DataDir() & "\meta\codes.csv"
    If Dir(p) <> "" Then
        If Date - FileDateTime(p) < CDbl(Cfg("銘柄一覧を取り直す日数")) Then Exit Sub
    End If
    Application.StatusBar = "JPX の上場銘柄一覧を取得中"
    Dim tmp As String: tmp = Environ$("TEMP") & "\autovest_data_j.xls"
    Download Cfg("銘柄一覧のURL"), tmp
    Dim wb As Workbook, v As Variant, r As Long, c As Long
    Dim cCode As Long, cName As Long, cMkt As Long, mkt As String, out As String, n As Long
    Set wb = Workbooks.Open(tmp, ReadOnly:=True)
    v = wb.Worksheets(1).UsedRange.Value2
    wb.Close SaveChanges:=False
    For c = 1 To UBound(v, 2)
        Select Case CStr(v(1, c))
            Case "コード": cCode = c
            Case "銘柄名": cName = c
            Case "市場・商品区分": cMkt = c
        End Select
    Next c
    If cCode = 0 Or cMkt = 0 Then Err.Raise vbObjectError + 2, , "銘柄一覧の見出し（コード／市場・商品区分）が見つかりません"
    out = "code,name,market" & vbLf
    For r = 2 To UBound(v, 1)
        mkt = CStr(v(r, cMkt))
        If InStr(mkt, "内国株式") > 0 And (InStr(mkt, "プライム") > 0 Or InStr(mkt, "スタンダード") > 0 _
                                         Or InStr(mkt, "グロース") > 0) Then
            out = out & CStr(v(r, cCode)) & "," & Replace(CStr(v(r, cName)), ",", " ") & "," & mkt & vbLf
            n = n + 1
        End If
    Next r
    If n < 1000 Then Err.Raise vbObjectError + 3, , "銘柄一覧が " & n & " 件しかありません。URL を確かめてください"
    EnsureFolder DataDir() & "\meta"
    WriteUtf8 p, out
End Sub

Private Function LoadCodes() As Variant
    Dim lines As Variant, i As Long, n As Long, a() As String
    lines = ReadLines(DataDir() & "\meta\codes.csv")
    ReDim a(0 To UBound(lines))
    For i = 1 To UBound(lines)
        a(n) = Split(lines(i), ",")(0): n = n + 1
    Next i
    a(n) = "1306"  ' 比較用ETF。国内普通株のマスターには含めない
    LoadCodes = a
End Function

' ---------- ファイルと git ----------

Private Sub CheckDataDir()
    If Not SendEnabled() Then
        EnsureFolder DataDir()
        Exit Sub
    End If
    If Dir(DataDir() & "\.git", vbDirectory) = "" Then
        Err.Raise vbObjectError + 4, , "データフォルダ（" & DataDir() & "）に GitHub のリポジトリがありません。手順書の「4」を確認してください"
    End If
End Sub

Private Function SendEnabled() As Boolean
    SendEnabled = (Cfg("GitHubに送る") = "はい")
End Function

Private Function GitLog() As String
    GitLog = Environ$("TEMP") & "\autovest-git.log"
End Function

Private Function GitRun(ByVal args As String) As Long
    Dim sh As Object: Set sh = CreateObject("WScript.Shell")
    GitRun = sh.Run("cmd /c cd /d """ & DataDir() & """ && git " & args & " >> """ & GitLog() & """ 2>&1", 0, True)
End Function

Private Sub CommitAndPush(ByVal msg As String)
    GitOrFail "add -A", "git add に失敗しました"
    If GitRun("diff --cached --quiet") <> 0 Then   ' 送るものがあるときだけ記録する
        GitOrFail "commit --quiet -m """ & msg & """", "git commit に失敗しました（手順書の4の名前の設定を確認）"
    End If
    GitOrFail "push --quiet", "GitHub へ送れませんでした"
End Sub

Private Sub GitOrFail(ByVal args As String, ByVal msg As String)
    If GitRun(args) <> 0 Then Err.Raise vbObjectError + 5, , msg
End Sub

Private Sub EnsureFolder(ByVal p As String)
    If Dir(p, vbDirectory) = "" Then MkDir p
End Sub

Private Sub WriteUtf8(ByVal path As String, ByVal text As String)
    Dim st As Object: Set st = CreateObject("ADODB.Stream")
    st.Type = 2: st.Charset = "utf-8": st.Open
    st.WriteText text
    st.SaveToFile path, 2
    st.Close
End Sub

Private Function ReadLines(ByVal path As String) As Variant
    Dim st As Object, s As String
    Set st = CreateObject("ADODB.Stream")
    st.Type = 2: st.Charset = "utf-8": st.Open
    st.LoadFromFile path
    s = st.ReadText
    st.Close
    s = Replace(Replace(s, vbCr, ""), ChrW$(&HFEFF), "")
    Do While Right$(s, 1) = vbLf: s = Left$(s, Len(s) - 1): Loop
    If s = "" Then ReadLines = Split("", vbLf) Else ReadLines = Split(s, vbLf)
End Function

Private Sub Download(ByVal url As String, ByVal path As String)
    Dim http As Object, st As Object
    Set http = CreateObject("MSXML2.XMLHTTP")
    http.Open "GET", url, False
    http.send
    If http.Status <> 200 Then Err.Raise vbObjectError + 6, , "ダウンロードに失敗（" & http.Status & "）：" & url
    Set st = CreateObject("ADODB.Stream")
    st.Type = 1: st.Open
    st.Write http.responseBody
    st.SaveToFile path, 2
    st.Close
End Sub
