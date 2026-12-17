# 模擬口座の評価

目的は注文時に分かる金額で受け付け、結果が不足する期間を識別すること。日次記録、銘柄別の日足、基準ETF、評価予定の全営業日を入力する。

- 99,800円の余力で指値1,000円を100株買う注文は、翌朝990円でも1,000円でも受けない。同日に受けた注文は指値で予約する。
- 翌営業日の日足が抜けたら後日の足で埋めない。期間の先頭・末尾の欠落、推薦ゼロ、約定ゼロでは正常判定を出さない。
- 完了条件は上記の回帰試験、既存の損失・欠損試験とデモの通過。赤信号がなくても利益の証明や実資金への移行承認には使わない。

## 最初の判定を残す

日付ごとに最初の模擬記録を採点対象に固定する。同じ内容の再保存は許可し、異なる内容の再保存は先の結果を残して停止する。別の試行は別フォルダに分け、元の評価に混ぜない。一つの銘柄について同じ役の判定を二度入れず、同じ注文候補も重複させない。複数の異なる役による判定は許可する。

同一・変更後の再実行、日付形式の不正、重複判定、二重提案を試し、最初の記録が残ることを確認する。日次資料と模擬記録で保存方法を共通化する。これは通常の保存経路の保護で、外部からの編集や試行回数の追跡は別途検証する。

## J-Quants Light の研究候補で日々の模擬記録を始める

日足・開示の照合済み資料、次の取引日、本人の既存のChatGPTログインを使う。通常候補の停止を維持し、別の検証帳簿で、寄り付き前の優先・見送り、翌日限定の指値、日足の保有・決済、費用込みの仮評価額を記録する。初回は仮の30万円、1枠100株、想定損失2%、決算前3暦日、片道費用0.05%、最長5営業日を比較用に固定。採用済みの資金・売買条件にはしない。

同じ日は1判定。AIは初回の5役、強気、弱気、再応答、リスク、統括、単独比較まで最大11回。過去の再実験や順序の追加検査は実行しない。見送り、仮条件外、取得不足、休日、期限切れ、重複、AI失敗、未約定、窓開け、保有継続、価格調整、欠測を検査する。通常のデータ取得、既存の事前登録、実口座・発注には変更を加えない。

### Windows での起動と確認

既存の J-Quants Light 取得が正常に動く、東京時間の本人のログイン環境で使う。取得タスクは変更しない。ローカルの検証済みソースを `%LOCALAPPDATA%\Autovest\paper-runtime` に配置する。下の例では未使用の配置先を指定し、実行に必要な Python モジュール、画面用ファイルと登録用スクリプトだけをコピーする。初回の日付は、実際に記録を始める営業日に合わせる。保存先を変えずに開始日を変えてはいけない。

```powershell
$first = '2026-12-17'
$runtime = Join-Path $env:LOCALAPPDATA 'Autovest\paper-runtime'
$python = (Get-Command python.exe -CommandType Application | Select-Object -First 1).Source
$pythonw = Join-Path (Split-Path -Parent $python) 'pythonw.exe'
@'
import sys, shutil
from pathlib import Path
import paper_daily
root = Path.cwd()
dest = Path(sys.argv[1])
dest.mkdir(parents=True)
for module in list(sys.modules.values()):
    path = Path(getattr(module, "__file__", "") or "").resolve()
    if path.is_relative_to(root) and path.suffix == ".py":
        target = dest / path.relative_to(root)
        target.parent.mkdir(exist_ok=True, parents=True)
        shutil.copy2(path, target)
for filename in ("RegisterPaper.ps1", "paper_dashboard.css", "paper_dashboard.js"):
    shutil.copy2(root / filename, dest)
'@ | & $python -E -s -B -X utf8 - $runtime
if ($LASTEXITCODE) { throw 'Runtime copy failed' }
& "$runtime\RegisterPaper.ps1" -PythonPath $pythonw -FirstDay $first
& $python -E -s -B -X utf8 "$runtime\paper_daily.py" --start $first
```

最後の行は読み取り専用。実行時だけ `--run` を付ける。既存タスクの上書きはしない。毎日17時10分に日足で仮計算、20時45分に夜間資料を使って確定。午前1時10分、7時40分とログオン時は未処理分の確認。既に確定していれば表示を更新するだけ。PCが起動してログイン済みであることと、取得・判定時のネット接続が必要。電源断からの復帰やログイン作業は行わない。

- `%LOCALAPPDATA%\Autovest\paper-light\latest.html` に直近の状況を表示。日付が古い場合は `Get-ScheduledTaskInfo -TaskName Autovest-Paper-Light` と取得元の状態を確認する。
- 日次記録は同じ場所の `journal`、取引日表は `calendar`、固定資料・AIの記録は `sessions` に保存。初回の5役と議論・統括・単独比較を使い、選択順・別モデル・過去の再検査を行わない。発掘された先の候補に欠損があれば、その日は資料がそろうまで保留する。
- 初回の失敗・中断で応答が不明な試行は再送しない。期限後の新規買いは見送る。過去の日足が欠けた場合や保有中の価格調整は保留し、後日の株価で代替しない。見送り、未約定、記録の欠落を区別する。
- 通常の候補提示が停止した日の検証結果は、通常の運用が可能だった日数に含めない。実口座への移行は別途判断する。上限11回はプログラム上の依頼数。契約枠の消費は入力と回答等に応じて異なる。停止は `Disable-ScheduledTask -TaskName Autovest-Paper-Light`。取得タスクと保存記録は残る。

## 本人用ダッシュボード

模擬資産と日々の判断を一緒に見て、会社ごとの強気、弱気、再応答、リスク、統括を保存済みの事実で確認する。入力は日次帳簿、固定資料と当初の回答、公式CLIの利用枠。帳簿と当初の回答を照合し、再判定・再発注・新規AI依頼なしで表示する。営業日と銘柄の切替、単独と統括の違い、未実施の役、使用量、仮資金と実口座の区別、利用枠が未取得または古い場合、異常時の従来画面の継続を確認する。

エクスプローラーに `%LOCALAPPDATA%\Autovest\paper-light\dashboard.html` を貼り付けて開く。画面右上の日付は分析資料の営業日。選択した日の翌営業日の判定を表示する。夜の確定前は日足の仮計算に印を付ける。日別の履歴から各日の議論に戻れる。簡易版は `latest.html`。どちらも本人用の記録を含むためローカルでのみ扱う。

定期タスクが画面を生成する。開いたままなら再読み込みする。最新の利用枠だけを再照会して表示を作り直す場合は次を実行する。株価の取得・判定・モデル呼び出しは行わない。

```powershell
& $python -E -s -B -X utf8 "$runtime\paper_daily.py" --start $first --dashboard
```

Codexの利用枠と追加クレジットはアカウント全体の取得時点の値。利用枠の照会に失敗すると前回値または未取得を示し、リセットを過ぎた使用率は隠す。日別のAI利用欄は本人用の模擬帳簿だけを集計する。入力にはキャッシュ済みの分を含む。

確認時は `python -m unittest tests.test_paper_dashboard -v` を実行し、ブラウザで表示幅を変え、候補とタブを切り替える。同日の再生成前後で帳簿、当初の資料・回答、依頼数が変わらないことを確認する。
