# 実在の会社で議論を検証する

この試験は、AIが日足や決算の観測から何を根拠にし、何を留保したかを確認するためのものです。実際の注文や資金配分は扱いません。通常の候補作成が止まった日でも、照合済みの研究資料がある場合だけ試せます。研究結果を通常運用に昇格させません。

## まず画面のどこを見るか

1. 初回に単独で評価した結果と、議論を読んだ統括の違いを確認します。「追跡」は観察を続ける見方です。「優先」は仮条件とリスクの点検を経た研究対象です。
2. 会社を選んで当初の強気の根拠、主な反証、再応答、見直し条件を確認します。株価由来の見方が複数あっても、独立した証拠として数えません。
3. 「議論の効果を検討」では同じ仮説のまま対話を加えたとき、どの判定が変わったかを見ます。「前の答えの影響」では、弱気役に自分の初回と強気の応答を見せる条件を別々に変えます。順序で変わる回答や資料の不足も残します。
4. 「その後の値動き」は翌営業日の始値から各終値までの価格比較です。当初の根拠が崩れた日と価格の上下は別に確認します。取引費用、配当、分配金、売買単位や約定を含む利益ではありません。

## 入力と費用の確認

Windowsの本人のユーザーフォルダに日次取得と照合の結果がある状態で、リポジトリのルートから実行します。[ChatGPTへのサインイン](https://developers.openai.com/codex/auth/)と[公式CLI](https://developers.openai.com/codex/noninteractive/)を使います。標準の推論設定は medium です。モデル名の指定、契約で使える範囲、残りの利用枠とクレジットの設定を実行前に点検します。Web画面のモードとは区別します。プログラムが制限するのは新しい依頼の回数で、トークン数・料金・サービス側の再接続を制限するものではありません。

`$day` は日次処理で照合された最新の営業日を指定します。以下は試験例です。資金30万円、1件2%、空き2枠、決算の3暦日前、保有なしは試験への入力値で、採用済みの売買条件ではありません。保存先は共有フォルダ・Gitリポジトリの外です。同じ対象日は同じ保存先を使います。

```powershell
$day = '2026-12-16'
$folder = Join-Path $env:LOCALAPPDATA "Autovest/personal-research/$day"
$run = Join-Path $folder 'trial'
$inputFile = Join-Path $folder "inputs/$day.json"
$primary = 'gpt-6.2-sol'
$peer = 'gpt-6.3-astra'
$cli = (Get-Command codex.exe -CommandType Application | Select-Object -First 1).Source
python team_inputs.py --date $day --out $folder --capital 300000 --risk-pct 2 --positions 2 --earnings-days 3
```

## 第4版で当日の候補を検証する

日次取得は資料を準備します。この試験の登録とモデルへの依頼は別に開始します。日足だけの受信時点と、夕方・夜間の決算を反映した時点を混ぜないでください。まず当日に照合が終わった日付で、前の節の `$day` と保存先を決め、入力を1回だけ固定します。すでに固定した日は元と同じ入力とフォルダを使います。

| いつ | 何を見るか |
| --- | --- |
| 日足を受け取った後 | 前営業日の登録があれば、その入力で1営業日目の価格を点検。新しい日付の候補と、前日の記号を混同しない |
| 夜間の更新後から翌営業日の9時前まで | 資料の日付、停止理由、開示と予定、試験の上限を確認。初回、リスクと統括の対照、全論点をこの順番で別々に登録 |
| 議論の登録後 | 当初の追跡・優先と見送り、反対材料、次に確かめる条件を確認。後からの補足は別枠。本人用画面から発注はできない |
| 1・5・20営業日目の日足を受け取った後 | 変更していない入力と同じ保存先で再生。比較ETFと当初の見直し条件を点検。価格不足を次の日で置き換えない |

通信・新規登録・モデルの依頼をせずに状態を確認します。

```powershell
python team_preopen_status.py --input $inputFile --folder $run
python team_preopen_run.py --input $inputFile --folder $run --limit 0
```

当日の登録を進めるときだけ、上限を指定します。以下の80は全段階を通した上限です。新しい依頼は未実施の分だけです。営業日の初回照合にはJ-Quantsへの接続が必要です。開始済みで結果が確認できない場合は保留し、同じ問いを再送しません。期限後に初回の判断をさかのぼって登録することもできません。

```powershell
$preopenCap = 80
python team_preopen_run.py --input $inputFile --folder $run --limit $preopenCap --register --codex $cli
```

3つの登録を確認したら、当初の結果と後日の価格を読むための新しいHTMLを出力します。確認したい日に出力名だけを変えて同じ資料を再生できます。

```powershell
$personalPage = Join-Path $folder ('review-' + (Get-Date -Format 'yyyyMMdd-HHmmss') + '.html')
python team_daily_review.py --input $inputFile --folder $run --risk-review --out $personalPage
```

初回が旧版で、全論点の検査を後から追加した場合は、[後日の点検](#前日までの評価を再点検する)にある補足の手順を使います。下の段階別の手順は個別の比較に使います。同じ日の登録を最初から重ねて試す必要はありません。

## 1回の検証

試験用の1件ずつの依頼をまとめる入口です。追加の回数は各実行で明示します。初回だけを実行し、翌営業日の9時前に価格比較用の登録を確定させてから、残りの対照試験へ進めます。実際にモデルを使うときも有料の生成API用キーは不要です。

```powershell
python team_research_run.py --input $inputFile --out $run --model $primary --peer-model $peer --codex $cli --limit 14 --through initial
```

初回が `complete` の場合だけ、照合済みの候補を翌営業日の寄り付き前に1度登録できます。最初の登録に限りJ-Quantsの取引カレンダーを照合します。当日の初回記録や基準日時が違う場合、未実施や不正な回答がある場合、すでに翌営業日の9時を過ぎた場合は新しい登録を行いません。後から登録時刻を戻しません。

```powershell
python team_forward.py --input $inputFile --folder $run --register
python team_forward.py --input $inputFile --folder $run --check
```

追加の検討を同じ試験で行う場合は、最初の評価を読み直し、残る最大52回だけを実行します。初回と後続を通して最大66回。資料がない担当や検査に該当しない主張では依頼が減ります。上限を使い切る目的で回答を追加することはありません。

```powershell
python team_research_run.py --input $inputFile --out $run --model $primary --peer-model $peer --codex $cli --limit 52
python team_research_run.py --input $inputFile --out $run --model $primary --peer-model $peer --limit 0
```

| 表示 | 意味 |
| --- | --- |
| `complete` | 指定した範囲の実行が終了しました。発注の許可を意味しません。 |
| `not_applicable` | その段階で検討する主張・資料がありません。次の段階に進めます。 |
| `limit` | 未実施の質問があります。新規依頼を追加するときは、同じ保存先・条件のまま、残りの回数を指定します。 |
| `held` | 依頼開始後に回答が取れないか、回答が不足・不正です。同じ試行では再送しません。 |

入力や設定、照合済みの記録が変わっている場合も停止します。別の保存先で同じ日を試し直し、気に入った結果を選んで登録する使い方はしません。検証方法と上限は[試験記録](TRIAL_AI_CALLS.md)にあります。

## 会社ごとの確認と価格比較

表示だけなら新しい質問はありません。生成先には毎回新しいファイル名を指定します。登録がない場合は `--prices` を外します。初回の試験だけ完了した場合は `--input`、`--folder`、`--out` だけで読めます。

```powershell
$page = Join-Path $folder ('report-' + (Get-Date -Format 'yyyyMMdd-HHmmss') + '.html')
python team_dashboard.py --input $inputFile --folder $run --repeat --extended --peer-model $peer --prior --quality --prices --out $page
```

1・5・20営業日目は登録時に決めます。期限の当日以降に日足が届いたら、登録時の基準日を使って点検し、上の画面を作り直します。欠損している営業日は翌日のデータで代用しません。

```powershell
python team_prices.py --date $day --save
```

## 過去の日付を使って調べる場合

日付を決めて日足だけの資料を固定します。当時の決算やニュースを復元する試験とは別です。保存済みの回答がそろっていれば `--limit 0` で検査できます。下の `--as-of` は試験の最終基準日です。実測に使った7日分では初回上限154回、逆張りを機械保留する補助試験も最大154回です。補助は初回と同じ質問・担当・設定を再利用します。上限は新たに許可する数に合わせて下げます。

```powershell
$past = Join-Path $folder 'history'
python team_history.py --as-of $day --folder $past --freeze
python team_history_trial.py --as-of $day --folder $past --limit 154 --codex $cli
python team_history_trial.py --as-of $day --folder $past --limit 0 --seal
python team_history_trial.py --as-of $day --folder $past --guarded --limit 154 --codex $cli
python team_history_trial.py --as-of $day --folder $past --guarded --limit 0 --seal
```

1段階ずつ結果を確認します。回答不備で保留した日はそのまま記録します。`--seal` は全日が保存済みなら保留も含めて固定します。保留を含むと終了コードは1です。未着手の後続日がある場合は固定できません。両方の確定後に価格を照合します。初回の判定の影響を調べる追加質問は完了した日だけで、最大56回です。

```powershell
python team_history_score.py --as-of $day --folder $past --save
python team_history_claims.py --as-of $day --folder $past --save
python team_history_prior.py --as-of $day --folder $past --limit 56 --codex $cli
python team_history_view.py --as-of $day --folder $past --prior --claims --out (Join-Path $folder 'history.html')
```

追加質問をしない場合は `team_history_prior.py` と表示時の `--prior` を省きます。過去の日付の試験は、価格を見てから決めた点検や学習済み情報の影響を排除できません。将来の日付での検証は、初回の事前登録から別に扱います。

## リスク担当と統括への事前情報の影響を調べる場合

任意の追加検査です。9段階の合計上限とは別に実測1日あたり最大6回だけを明示して実行します。リスク担当には他者の見方と議論を、統括にはリスクの注目点だけを伏せ、元の情報を持つ場合と比較します。リスクの要確認が仮条件で決まった場合も、確認先は担当が選べます。これらは当初の評価を更新しません。

```powershell
python team_risk_probe.py --input $inputFile --out $run --model $primary --codex $cli --limit 6
python team_risk_probe.py --input $inputFile --out $run --limit 0
```

過去分は初回で完了した日だけ調べます。最大7日で42回です。画面には `team_dashboard.py` または `team_history_view.py` の引数に `--risk-probe` を追加し、新しいHTMLファイル名を指定します。

```powershell
python team_history_risk.py --as-of $day --folder $past --codex $cli --limit 42
python team_history_risk.py --as-of $day --folder $past --limit 0
```

## 対話の比較対象も先に固定する場合

手元の初回登録と同じ会社が対象です。9段階とリスクの表示範囲の検査がそろっている場合、翌営業日の9時になる前に追加で登録できます。初回登録の評価・会社・時刻は変わりません。登録に新しい推論や価格取得はありません。

```powershell
python team_controls.py --input $inputFile --folder $run --peer-model $peer --register
python team_controls.py --input $inputFile --folder $run --peer-model $peer --check
$page = Join-Path $folder ('controls-' + (Get-Date -Format 'yyyyMMdd-HHmmss') + '.html')
python team_dashboard.py --input $inputFile --folder $run --repeat --extended --peer-model $peer --prior --quality --prices --risk-probe --controls --out $page
```

主な比較は5営業日目。1・20営業日目も併記します。全候補と比較の両側がそろっている日のみ差を確認できます。「支持を維持」はもとの強気の仮説に対する判断です。株価上昇への投票として扱いません。

## 営業日が変わるとき

1. まず前日分の入力と保存先のまま、上限0で再生します。初回の登録照合と、実施した追加試験の照合を確認します。予定日が来たら、価格を確認する引数は前日分の基準日のままです。
2. 1営業日目の比較は、翌営業日の始値から同日の終値までです。日足の照合が終わるまでは「日足待ち」。比較ETFや対象会社の価格がそろわない場合も日付を飛ばしません。始値と終値があるだけでは実際に売買できたとはいえません。
3. 別の営業日の研究を始める場合は新しい基準日を指定し、最初の手順から別のフォルダへ固定します。夕方の開示と翌日未明の開示は受信時点が異なります。すでに固定した資料に後から届いた情報は混ぜません。
4. S01などの会社記号はその日の候補の並びによって変わります。同じ会社を複数の日で調べるときは、端末内の会社コードと基準日を両方確認します。実際のコードはモデルへ渡しません。

## 画面の見方の例

12月16日分では4社のうち3社を単独と統括の双方が追跡。単独だけが1社を優先し、統括に届く前にその1社はリスク面の確認のため優先候補から外れました。同じ会社でも「追跡」と「優先」の結論は異なります。追加検査の順序によって判断が変わる場合も初回を維持します。株価の比較は[開発計画](ROADMAP.md)の予定に沿って確認します。

## 前日までの評価を再点検する

初回と追加の対照を登録済みの日付について、手元にある翌営業日の資料と照合できます。以下は読み取りだけです。前日分の入力・出力・指定モデルを使います。

```powershell
python team_transition.py --input $inputFile --folder $run --peer-model $peer
```

`not_due` は最初の確認時刻前、`awaiting_data` は日足待ち、`awaiting_study` は当日の候補資料待ちです。`no_candidates` は資料を確認済みで当日の研究候補がない状態です。前日の会社が当日も残った場合は両日の記号を対応付けて表示します。入力の不一致で止まった場合は件数を採用しません。

### 会社が公表した決算短信で後日点検する

初回後に別途入手した資料で、初回に照合した実績を確かめます。初回の入力を作り直さず、確認できた当期・前年の売上と営業利益、連結範囲の変更の有無を別記します。連結範囲が変わった場合に、その寄与額を自動で算出することはできません。会社の説明、発表時刻、遡及修正の有無は該当する資料で確認します。

```powershell
$sources = Join-Path $folder "issuers"
$review = Join-Path $folder "issuer-review"
python team_filings.py --input $inputFile --sources $sources --out $review
```

- 研究入力は当時の `team_inputs.py` のファイル。リポジトリ外の本人専用の別フォルダ `$sources` に候補ごとの `S01.pdf` 等と、基準日を名前にした `YYYY-MM-DD.json` を保存します。後者は `date` に基準日、`sources` に全候補記号をキーにした辞書を持ちます。記号ごとに出典 `url`、実際の取得日時 `received`（時差付き）、PDFの `sha256`（小文字16進）を記します。初回照合後の取得日時と開示番号付きURLを検査します。1つのフォルダは1日分です。
- この点検に限り手元のPythonに `pypdf` が必要です。6.21.4で実測しました。コマンドは外部通信せず、保存先の `filings` に照合記録を1回だけ確定します。取得元サーバーの真正性や訂正開示の網羅はこの検査の対象外です。
- 日本基準の中間・第3四半期で、先頭2ページの表が対応書式の場合のみ。短信の金額は百万円単位、ダッシュは未記載として照合します。増減率は公表値の丸め方が異なるため金額の一致とは区別します。PDFの読み取りが曖昧、会社が不足、保存内容が不一致なら停止します。

### 追加資料から意見を変える条件を照合する

`team_filings.py` の記録を作成後、同じ端末の `$review/claims/YYYY-MM-DD.json` に、当初の評価に影響しない試験を用意します。4条件のうち最初は元資料の業績比較だけを見ます。残りは追加資料を含め、単独、相手の最初の判定への反証、自分の初回と相手の反証を読んだ再応答を比べます。相手の反証は当人の初回を参照しています。2モデルで双方の向きに行い、答えの選択肢を逆順にしたときも調べます。銘柄や文章の順番は固定します。

- `date` は基準日、`review` は確定した決算照合記録の `checksum`、`rows` は全候補の記号ごとの辞書。各社に `notes` と `tests` を用意します。元の入力と資料の照合は実行ごとに行います。
- `notes` は資料に即して実施者が選んだ `kind`（NOTESのキー）、`page`（表紙から1起算）、`anchors`（そのページだけで一意に一致する短い文字列のリスト）を持つ要素の配列です。項目の順に D1、D2… を割り当てます。抽出した文字列の一致、資料の解釈、因果の証明は区別します。
- `tests` は `claim`（CLAIMSのキー）と判定基準 `base`（元資料だけ）・`full`（追加資料込み）の配列を持つ要素のリスト。判定基準は判定に続けて許容する根拠記号を列挙します。たとえば `["支持","F2"]`、`["矛盾","D1"]`、`["未確定","不足"]` です。送信する内容は定型の主張と観測、表示対象の意見、選択肢だけです。基準は送信しません。
- 先に上限0のプレビューで主張・判定基準を点検します。本試行前にローカルへ試験の条件と採点基準を固定します。4条件を両方向・両順で最大16回、全社・全問を各回にまとめて依頼します。1回でも不備があればその時点で留保します。実施後に上限0で再生します。

```powershell
$argsFiling = @("--input", $inputFile, "--out", $run, "--sources", $sources, "--review", $review, "--peer-model", $peer)
python team_filing_debate.py @argsFiling --limit 0 --preview
python team_filing_debate.py @argsFiling --model $primary --codex $cli --limit 16
python team_filing_debate.py @argsFiling --limit 0
```

判定一致、根拠まで一致、未確定の断定、選択肢の順序による相違を分けます。根拠までの一致は未確定で適切に「不足」としたものを含みます。資料追加で新たに結論を出せる項目が増えても、同じ情報を見た単独との比較がなければ対話の効果とはいえません。選んだ事例に限る探索で、知識の網羅・正確さ・将来の運用成績は保証しません。

### 主体を省いたことの影響を確認する

初めの決算試験で、要約が「債権者」としていた主体を、主張は「金融機関」に限定していました。要約だけでは留保が妥当でも、元の採点基準では不一致になります。元の結果をそのまま保存し、同じPDFで主体が明記された箇所と開示番号を確認したときだけ、要約の「債権者」を「融資元の金融機関」に替えた別試験を行います。

```powershell
python team_filing_consistency.py @argsFiling --limit 0 --preview
python team_filing_consistency.py @argsFiling --model $primary --codex $cli --limit 24
python team_filing_consistency.py @argsFiling --limit 0
```

選択肢の順序とモデルの組ごとに、変更なしの再試行と文言を替えた試行を交互に実施します。両方でモデルに見せる相手の反証は最初の試験で得たものを固定します。相手の発言まで変わる場合の結果は測れません。初回、再試行、文言変更は検査した日・会社・主張に限る事後の探索です。

### 業績の比較で何が変わったか

新たに固定する第4版から、同じ通期を対象にした営業利益の会社予想が、前回の発表と比べてどう変わったかを明記します。会社の売上予想・当期の実績・期初の予想とは区別します。決算に比較上の注意があれば、当初に照合した注記の種類も示します。注記と営業利益の増減が同時に確認できても、寄与の方向や金額は推定しません。

既存の第1〜3版を読み直すときは、当時の情報の示し方で再現します。第1〜3版では予想の対象を省略した依頼があり、特定の注記があるときも「会計方針変更など」と例示しました。第4版の再点検は別フォルダで行い、後から入手した説明文や検査の結果を元の判断や将来の登録に含めません。

```powershell
python team_version_trial.py --input $inputFile --revised $revisedFile --out $run --model $primary --codex $cli --limit 14
python team_version_trial.py --input $inputFile --revised $revisedFile --out $run --limit 0
```

`$inputFile` は保存済み旧版、`$revisedFile` は同じ日と同じ取得時刻に照合された第4版の入力です。日次の取得回が変わっている場合は比較できません。候補別の全観測・資料の出所・仮条件が一致し、旧版で初回試行を完了していることが条件です。条件がそろえば、質問、担当、出力形式が同じ依頼の初回回答を再利用します。第1版との比較では出来高の表記と逆張りの機械保留も変わります。判定が動いても一つの変更だけに起因するとはみなしません。

### 初回の評価と後から分かった事実を一緒に読む

次のコマンドは、初回・第4版の点検と、決算の2種類の追加試験が完了した場合に使います。本人用の新しいHTMLファイルを作成し、モデル呼び出しは行いません。会社名や金額を含むため、リポジトリや共有フォルダの外に保存します。

```powershell
python team_filing_view.py --input $inputFile --revised $revisedFile --folder $run --peer-model $peer --sources $sources --review $review --out (Join-Path $review "filing-review.html")
```

上段では同じ時点の資料でどの担当の判断が変わったかを比較します。下段では、後で確認した決算の出典と主張を会社ごとに表示します。各主張を開くと、モデル・順序別の判定と根拠が見られます。表示される主張には、反証を調べるためにあえて資料と矛盾する内容も含めています。出典へのリンクはクリックすると公表先のPDFを開きます。

### 各月の最初の営業日に調査日を広げる

研究用の別フォルダに、先に照合した過去の試験と重なる日、調査期間と抽出規則を保存します。以下は2025年4月から2026年12月の例です。先に試した日付の記録がない場合だけ `--prior` を省略します。

```powershell
$monthly = Join-Path $env:LOCALAPPDATA "Autovest/monthly-sample"
$firstMonth = '2025-04-01'
$fromMonth = $firstMonth
$asOf = '2026-12-16'
$prior = Join-Path $past "history/$asOf.json"
$months = @("--from-month",$firstMonth,"--as-of",$asOf,"--folder",$monthly,"--prior",$prior)
python team_monthly.py @months --plan
python team_monthly.py @months --fetch
python team_monthly.py @months --freeze
python team_monthly.py @months --check
```

最初の計画には取引所カレンダーを使います。取得時は日次で保存済みの上場一覧と日足を優先し、足りない分のみ契約済みのLightに照会します。中断時は同じ引数で取得を再開できます。候補の保存と再確認は通信なしで、初月の前99営業日から最終日までの資料を照合します。日次保存先と同じ場所や、その親・子には保存できません。

各時点までの連続100営業日を確保できた銘柄から最大5社。候補や指標は後日取得して復元した値で、当時に記録した判断ではありません。前回と同じく業績・開示・決算予定を補いません。資料の取得だけでAIの呼び出しや成績計算は行いません。

### 月初の対話、重なる日の扱い

前節と同じ `@months` を使います。まず資料と過去の回答の一致を通信なしで確認します。初回の実行は対象を1日目までに区切る例です。 `$cli` は本人がChatGPTでサインインした公式CLIのパスです。

```powershell
python team_monthly_trial.py @months --limit 0 --check-inputs
python team_monthly_trial.py @months --through 2025-04-01 --limit 22 --codex $cli
```

実際に依頼する場合は対象日の最後と、今回追加してよい依頼数を指定します。途中で上限に達したら、入力や実行設定を変えず上限を指定して再開します。1日22回まで、過去と同じ日は追加0回です。先の検査と重なる日は、先の初回と逆張りの補助試験を両方再現して、後者の結果を使います。新規分の集計に前の回答は入りません。

```powershell
python team_monthly_trial.py @months --limit 0 --seal
python team_monthly_trial.py @months --limit 0
```

最後の2行はすべての対象日の試行後に行います。途中の日があれば確定できません。実行失敗や不正回答で保留した日は選び直しません。保留日を含むと終了コードは1になるため、各行の保留と未完了を区別してください。確定後は再生専用です。

### 月ごとの試験を価格と照合する

すべての月の試行を確定した後、同じ `@months` で集計します。2行目で保存済み記録を再計算します。どちらもJ-Quantsやモデルの呼び出しはありません。

```powershell
python team_monthly_score.py @months --save
python team_monthly_score.py @months
```

主な比較は翌営業日の始値から5営業日目の終値までです。単独で追跡した群と統括が追跡した群の両方があり、全候補の値動きが分かる日だけを同じ重みで平均します。1・20営業日目も補助的に確認します。比較対象は同日全候補とETF（1306）です。期間未到来、会社ごとに価格が欠けた場合、追跡なし、回答なしはゼロに数えません。実際に売買したときの利益や注文成立の見込みは求めていません。

`full` は全月を対象にし、`new_dates` は先の検討と重なる日を除いています。いずれも過去の事後調査です。A、B とその逆順は、仮説に懸念があった場合の別の対照です。「観測」群と「対話」群で支持を維持した会社を比べており、単独・統括の追跡群とはそれぞれ違う会社・日数になります。

### 意見が変わったとき、同じ質問でも揺れるかを確認する

```powershell
python team_monthly_quality.py @months --save
python team_monthly_quality.py @months
```

この検査は全月の回答を確定した後に使えます。価格の採点結果は使いません。初回では主な反証だけを強気の応答先としています。続く対話では仮説に関係する全論点を指定し、強気役がどの事実でどう答えたかを見ます。質問形式によって直接の回答を求めているため、回答数が増えただけでは質の向上を示せません。

弱気の初回と、同じ質問を再度受けたとき、初回と強気の返答を一緒に読んだときの判定を比べます。たまたま判定が変わることや、先に示された自分の回答の影響は残ります。統括の仮説、懸念、確認先はモデル2種と選択肢2順で比較し、4条件が共通して変わる場合と条件によって変わる場合を分けます。モデル間の一致を証拠の件数に加えません。

### 月初の結果を本人用の画面で読む

```powershell
python team_monthly_view.py @months --out (Join-Path $monthly "summary.html")
```

初めに5営業日目までの比較可能日数、平均差と会社の構成が変わった日数が出ます。「反論への応答と、判定の揺れ」では、誰が同意したかと、根拠が増えたかを区別して読んでください。月の一覧では、統括の方が上回った場合は右側、下回った場合は左側に差を表示します。価格の下落中に損失が小さかっただけでも右に伸びます。

月を選ぶと、価格を調べた起点と各終値の日付、全社の追跡評価、強気・弱気・リスクの着眼点を確認できます。月ごとの詳細を開くと再試行や反証を読んだ結果と、最優先から外れた懸念も表示されます。会社名を含むこのファイルは個人用です。

### 月初の会社を変えず、後で取得した決算を公表日時で分ける

日足のみの月初の候補を保存後、J-Quantsの[決算サマリー](https://jpx-jquants.com/ja/spec/fin-summary)を銘柄ごとに個人用の別の場所へ取得できます。日次資料の保存先は変更しません。`$version` は取得作業に付ける日付です。検査期間の最終日以降、取得を始める日までの日付を指定します。

```powershell
$version = "2026-12-17"
$snapshot = $version
$archive = Join-Path $env:LOCALAPPDATA "Autovest/research-disclosures"
$disclosures = $months + @("--snapshot",$version,"--archive",$archive)
python team_monthly_filings.py @disclosures --fetch
python team_monthly_filings.py @disclosures --save
python team_monthly_filings.py @disclosures --check
```

最初の行程で照合対象を記録し、同じ取得版と銘柄で保存した履歴を再利用します。途中で通信が止まったときは同じ引数の取得を再実行します。保存と再照合は通信しません。この段階ではモデルに依頼しません。

判断の基準は日本時間15時30分ちょうどまでの公表です。順番は開示日と時刻を使います。前年同期・会計基準・連結と単体をそろえ、通期営業利益の会社予想は同じ年度の前回発表が確認できる場合に限って増減を示します。直近7暦日の確認は同サマリーに収録された決算短信、業績・配当予想の修正の有無に限ります。PDFだけの公表や一般ニュースはこの手順では取得しません。

保存時に元の履歴を開示日時で絞っても、後日の訂正や削除前の内容を再現できるとは限りません。日次の実測とは別に評価し、実際の取得日時も残します。

### 日足の対話を確定した後で決算を追加する

日足のみの全日分を確定し、決算と開示の履歴も保存してから、同じ `@disclosures` で行います。1行目では入力と前の回答だけを照合します。2行目は初日分の試験の例で、続く日も対象日の最後と新規回数の上限を指定します。

```powershell
python team_monthly_filing_trial.py @disclosures --limit 0 --check-inputs
python team_monthly_filing_trial.py @disclosures --through 2025-04-01 --limit 24 --codex $cli
```

担当、モデル、質問文、選択肢が一致するときは、日足だけの回答を使います。単独・強気・弱気・統括など、決算が追加されて目にする材料が変わる場合は新しく聞きます。前年との比較ができない場合には、会計基準や連結区分が違う可能性など、確かめられた不足の理由に限って伝えます。注記が利益にどれだけ影響したか資料から分からないとき、対話でその寄与を断定する回答は受け付けません。

```powershell
python team_monthly_filing_trial.py @disclosures --limit 0 --seal
python team_monthly_filing_trial.py @disclosures --limit 0
```

全対象日の試行後に確定・再生します。取得後の訂正、質問文の変更、回答自体の揺れが含まれる可能性があります。日足だけの結果と異なっても、変化した一つの指標だけに帰することはできません。

### 同じ月だけで決算を加えたときの違いを比べる

```powershell
python team_monthly_comparison.py @disclosures --save
python team_monthly_comparison.py @disclosures
```

日足のみの価格集計と決算追加の全試行を保存してから実行します。追跡先や理由の変化はどちらの試験も成立した会社で調べます。価格比較は日足での単独・統括、決算追加の単独・統括の4群と全候補に値がある同じ日に限ります。全社を見送った月の見送り自体の価値は含みません。日足のみの比較で集計できた日数と異なることがあります。

`chart_gap` と `filing_gap` は各条件での統括と単独の価格変化の差、`gap_shift` は前者から後者に移ったときの差の変化です。仮に差が縮まっても、単独側の値動きが変わった可能性もあります。元の4群それぞれの平均と、1か月ずつ除いた影響を併せて確認します。日足のみの主な比較をこの結果で置き換えません。

### 決算がある場合とない場合を会社ごとに読む

```powershell
python team_monthly_comparison_view.py @disclosures --out (Join-Path $monthly "with-disclosures.html")
```

上部の「追跡に変更」は、日足だけでは追跡しなかった会社を、決算を加えると統括が追跡した件数です。単独の変化はその下に併記します。評価が変わることと根拠が変わることが同時に起こる場合があります。4群の比較はすべて追跡の対象があり、価格もそろった日だけです。

月を選ぶと会社ごとに、同じ役の判断を日足のみから決算追加への順で表示します。各月の「業績の比較と公表日時・履歴の取得日時」を開くと、翌日以降に実際に取得した時刻と、比較に使った決算の公表時刻を別々に確認できます。その下で決算追加と日足のみの両方の論点を開けます。

### 元の日足と回答からの検算

```powershell
python team_monthly_check.py @months
python team_monthly_check.py @disclosures
```

前者は日足だけの月別集計を、後者は決算を含む4群の比較を、対応する集計の保存後に確認します。元の回答から対象会社を作り直し、未調整の始値と終値、期間中の調整係数を使って十進数で別計算します。最初の始値当日の係数は使いません。全月と過去の試験で検討した日を除く場合の両方で照合し、記録は変更しません。元データ自体や取引の成立を保証する検査ではありません。

### 追跡先の金額の感度を調べる

```powershell
# 月初の入力を保存した後、価格集計を見る前に一度だけ条件を固定
python team_monthly_cash.py @months --plan
# 日足だけの集計を確定後
python team_monthly_cash.py @months --save
python team_monthly_cash.py @months --check
# 決算追加の比較も終えたときに、両試験がそろう日で再計算
python team_monthly_cash.py @disclosures --save
python team_monthly_cash.py @disclosures --check
```

研究用の仮条件です。元手30万円を2枠に分け、各枠は直前残高の半分まで。各月初の引けで評価した追跡先のうち、終値で100株と仮の費用が収まる会社を候補記号の順で2つまで選びます。翌営業日始値の100株と仮の費用が上限を超えるときはその枠は現金のままです。5営業日目の終値で精算して次の月に繰り越すと仮定します。[東証の内国株の売買単位](https://www.jpx.co.jp/equities/trading/domestic/03.html)を参考にした仮想比較です。

価格の主な比較では追跡なしの日は対象外ですが、この金額の試算では回答済みで追跡しなかった月を現金待機にします。回答・価格・候補がそろわない月とは区別します。各月で実際に仮配分があった日だけで勝ち・負け・同額を集計します。比較ETFは仮配分額と同額を同じ期間に保有した理論値です。日々の引け評価と最初の元手を含むピークからの最大下落を計算します。

片道0.05%の価格ずれを基本とし、0%・0.10%と選択順を逆にした場合もより良い条件への切り替えはせず併記します。配当・分配金、税、手数料、利用料は含めません。決算予定が未確認の候補を仮に追跡した場合の価格差を見る試算で、注文成立、値幅制限、損切りや保有時のリスク基準を検証するものではありません。実際の注文、既存の30社の検証、登録済みの将来検証とは分けて扱います。

### 仮配分の金額と対象外の会社を表示する

```powershell
python team_monthly_cash_view.py @months --out (Join-Path $monthly "chart-amounts.html")
python team_monthly_cash_view.py @disclosures --out (Join-Path $monthly "all-amounts.html")
```

それぞれ、対応する金額試算を保存した後に使用します。集計した月、現金のままの月数、費用と同額を比較ETFに配分した場合を確認します。月別の表には配分した会社と、追跡しても予算や枠を理由に外れた会社を示します。日足のみの前者と、両試験を同日にそろえた後者とでは比較できる月数が異なる場合があります。

### 議論した条件の変化を後日の日足で検査する

```powershell
python team_monthly_claims.py @months --save
python team_monthly_claims.py @disclosures --save
```

日足のみの場合は対話の集計と価格比較、決算を加える場合は両方の価格比較を保存してから実行します。`--save` を外すと再計算して保存済みの集計と照合します。月初に確認した100日分に当日までの価格を足して再計算します。1・5・20営業日のうち、到来した期間だけを調べます。

強気の高値突破は当初の高値が基準です。弱気の懸念に対しては各日の直前60日間の高値とその日の終値を比較します。各指標で一度でも基準を上回った件数と、最終日に上回った件数を併記します。初回に弱気役が選択しなかった材料と、2モデル・両順のいずれかで重視されたあと全てで最優先から外れた材料には重なりがあります。議論後も重視された材料には議論後に初めて挙がったものも含みます。未到来、試験の未成立、資料不足、決算待ちは見直し条件の成立や解消に数えません。

### 引け後から期限までの決算を調べる

```powershell
python team_monthly_followup.py @disclosures --save
```

各月初の判定後の決算を、初めて発表された時刻に限定して照合します。対象は基準日の15時30分を過ぎてから各期限の15時30分までです。引け後の開示を含みます。取得版と元の回答は変わりません。

決算追加の対話と日足による条件検査を保存した後で使います。売上高・営業利益は、次に公表された期の決算とその前年同期をそろえて増減率を調べます。営業CFは正負を確認します。公表時刻が同じで複数行あるときや、注記・同一期間の訂正・開示不足により比較できないときは、不明として理由を残し、さらに後の資料を代用しません。予想は同じ通期と範囲の営業利益予想だけを比べ、据え置きなら下方修正にも上方修正にも数えません。個別の会計上の注記が業績に与えた影響の確認には別途本文が必要です。

確認したのは後で取得した同じ履歴に現れた公表だけです。当時の受信の再現、訂正の完全な復元、将来の株価や会社業績の予測、売買の判断には使えません。

### 会社の議論と検証結果をまとめて読む

```powershell
python team_monthly_claim_view.py @months --out (Join-Path $monthly "chart-claims.html")
python team_monthly_claim_view.py @disclosures --out (Join-Path $monthly "claims.html")
```

日足の見直し条件の検査を保存してから使います。決算も追加した場合は、その後の開示の確認も保存します。見たい年月を選び、会社名から強気の主張と懸念ごとの応答を開きます。対話前後で重視されたかと指標がどう変わったかを区別し、後日も比較できなかった点は理由とともに残します。本人の端末内で読むファイルです。

### 同じ異論を独立に再点検する

`team_rebuttal.py` では、議論した売買候補にどの比較が当てはまるかを検査します。対象は当初の指摘全件です。適切な照合先・今回の比較方向・直接の根拠の3項目を、元の指標の定義から先に決めます。異論を優先するか、強気の仮説を今後も支持するかはこの採点の対象外です。

当初の強気の根拠・指摘・当時の応答を共通にします。今回の強気側が資料を引用して発言し、弱気側には、自分の初回の見方（関連と影響）、今回の強気の応答の表示を一つずつ切り替えます。何も付け足さない条件と同じ質問をもう一度行います。選択肢の逆順では各条件の順序も逆にします。強気の応答は通常順で得た内容を両順で固定し、強気の逆順は独立の照合用です。比較元の指標を伏せる対照では、同じ会社のほかの設問からもその時点の指摘対象の比較を除きます。当時の資料だけで現時点の判断はしません。

例えば指標が比較対象を上回ったかを答えられても、価格上昇の予測が当たったことにはなりません。選択肢、言い方、前の応答から受ける影響が混在するため、条件による相違は探索として扱います。

### 当初の議論と後日の日足を使う

```powershell
python team_rebuttal_run.py --input $inputFile --folder $out --horizon 0 --limit 0 --inspect
python team_rebuttal_run.py --input $inputFile --folder $out --horizon 1 --limit 0 --inspect
python team_rebuttal_run.py --as-of $asOf --folder $past --horizon 5 --limit 0 --inspect
```

`$inputFile` は初回の入力、`$out` はその試験の保存先です。対象会社・元の判断を寄り付き前の事前登録と照合します。0は元の入力と同じ時点をもう一度読む条件で、後日検証と区別します。1・5・20は到来した期間に限り、照合・保存済みの日足を使います。決算の更新はこの追加の日足から判断しません。`$asOf` と `$past` は以前の日足試験の基準日と保存先です。過去の5営業日目の検査では、逆張りの保留を追加した補助試験を全日使います。

`--inspect` を外して、`--limit` に新規依頼上限、`--codex` に初回と同じ公式CLIの場所を指定すると実行します。1日分は最大24依頼。途中で区切る場合は `--through` に対象の最終日を指定できます。上限0で `--inspect` を外すと保存済み回答を照合します。実測の株価の日付、元の入力の時刻、照合先の営業日、実際の依頼時刻を混ぜないように記録します。回答や契約データは端末内だけに保存します。

### 各指摘について応答・根拠の対応を読む

```powershell
python team_rebuttal_view.py --input $inputFile --folder $out --horizon 0 --out (Join-Path $out "same-check.html")
python team_rebuttal_view.py --as-of $asOf --folder $past --horizon 5 --out (Join-Path $past "later-check.html")
```

指定の期間の試験を完了した後、保存した全応答を再生して表示します。実測で後日の資料を確認した場合は、保存した期間に合わせて `--horizon` を変えます。「今回」はその検査の期限時点です。通常順の強気の返答を軸にし、弱気の独立した見方と応答を見せた場合の両方を載せます。誤った引用があれば、会社の指摘を開いて条件や順番を参照できます。同じ問題を条件を変えて検査した回答数は、独立した標本数として扱いません。

### 未解決の反証を統括に伝える準備

```powershell
python team_rebuttal_brief.py --input $inputFile --folder $out --horizon 0 --save
python team_rebuttal_brief.py --as-of $asOf --folder $past --horizon 5 --save
```

対象の再検査を完了してから使います。全条件の引用と判断を元の資料から再計算し、正誤の記録が違えば停止します。当初の主張と結論を変更せず、対話前後に優先された論点とそれ以外を保持します。同じ資料なのに回答が揺れた場合、誤った引用や確認先、裏付けのない断定があった場合は、統括に渡す材料で確認を保留します。保留は入力不足や試験での不一致を意味し、会社への評価とは別です。当時の応答に別の指標が使われた場合は、論点を解消した根拠と解釈しないよう区別します。

複数の役が同じ誤りに同調する可能性を踏まえ、発言が多い側の主張を事実として扱いません。[同調を検査した研究](https://aclanthology.org/2025.findings-acl.1141/)と[複数モデルの判定の偏りを検査した研究](https://aclanthology.org/2025.findings-emnlp.941/)は検査を設計する参考に限り、日本株での効果の根拠にはしません。

### 統括に議論を渡した場合の比較

```powershell
python team_lead_review.py --input $inputFile --folder $out --horizon 0 --limit 0 --inspect
python team_lead_review.py --as-of $asOf --folder $past --horizon 5 --limit 0 --inspect
```

統括向けの報告を保存した後に使います。各条件で同じ資料を使い、観測のみ、当初の議論の追加、さらに検査済みの資料の記号を表示、議論の追加と同じ質問を再試行、の4条件を各モデルで検査します。通常順と逆順を含め1日最大16回です。匿名の比較文に以前の主張、当時の弱気の評価、強気の応答の要点を添えます。資料の対応を示す条件でも判断の正解や採点は渡しません。

`--inspect` を外し `--limit` に新規依頼上限、`--codex` に初回と同じ公式CLIを指定して実行します。上限0で既存の試験を再生します。比較方向の不一致と次に調べる材料の理由の不一致を別々に集計します。仮説への支持が変わること自体や、別の懸念を重く見ること自体を誤答にはしません。

### 統括の意見差と確認しておく事項

```powershell
python team_lead_review_view.py --input $inputFile --folder $out --horizon 0 --out (Join-Path $out "first-review.html")
python team_lead_review_view.py --as-of $asOf --folder $past --horizon 5 --out (Join-Path $past "later-review.html")
```

統括の比較を完了した期間でのみ使います。最初の表で担当や順序の違いを確認し、会社名から未確認の開示、当初の指摘、別の指標での応答と全条件の判定をたどれます。意見差は資料番号を添えた場合について示します。全条件での比較対象の読み違いと、選択理由が当該の比較と矛盾した場合は、担当と該当箇所を表示します。

### 追跡する会社を変えた影響を照合する

```powershell
python team_monthly_attribution.py @months --save
python team_monthly_attribution.py @disclosures --save
```

各試算の保存後に実行します。`--save` を外すと保存値と照合します。日足だけの場合にはその日の単独と統括がともに追跡先を選んだ月を調べます。決算を追加した場合は4群すべてが選んだ月に絞るため、日足の比較結果が前と異なる場合があります。

追跡した会社に等分した比重の差に、同じ日の会社の騰落率と比較ETFの騰落率の差を掛けます。合計は各方式の追跡平均の差と一致します。個々の内訳は基準の取り方で変わります。両方が選んだ会社も、全体の会社数によって比重が変わります。

仮の資金で試算する場合は追跡先がなく現金を持った月も含めます。仮配分の違い、費用後の差、同じ投下額の比較ETFの差を別々に記録します。月初の保有資金も前月までの結果を反映して異なる場合があります。会社を入れ替えたことだけの効果とは限りません。

### 月の差から各社の判断までたどる

```powershell
python team_monthly_attribution_view.py @months --out (Join-Path $monthly "choices-chart.html")
python team_monthly_attribution_view.py @disclosures --out (Join-Path $monthly "choices-all.html")
```

対応する会社ごとの寄与を保存した後で、個人用の新規ファイルに書き出します。5営業日目の平均差が大きいときは、1か月ずつ外したときの幅と、平均差を左右した月のリンクを見ます。会社の判断には当初選んだ根拠を示します。追跡しなかった月の価格差をゼロとはみなしません。4群のうち1群でも追跡のない月は価格の共通比較から外れ、仮の金額には含まれる場合があります。

### 強気の根拠のその後と、いったん外れた懸念の確認先

統括の確認画面には、強気の根拠と同じ指標が今回の観測に含まれているかを表示します。後日の株価だけを受け取った場合、決算は資料なしです。高値更新は各日の直前の60日間と比べるため、当初の高値を上回り続けたことと区別します。仮説の支持を続けたことだけで、指標がそのままとは判断できません。

議論前に重視して後回しになった論点と、初めから最優先に挙がっていなかった論点を分けます。次の確認先に一度でも挙がった論点数と、重複を含む回答数を並べます。同一担当・同一順の2回の答えが異なる場合と、2回とも同じで資料番号付きのときに違った場合を分けます。いずれも統括の意見の変化の点検で、当初の見方や提案は変更しません。

### 当初に突破した高値と今回の直前高値

```powershell
python team_anchor.py --as-of $asOf --folder $past --horizon 5 --save
python team_anchor.py --input $inputFile --folder $out --horizon 1 --save
```

同じ期間の反証の再検査が完了してから実行します。過去の補助試験は5営業日目、実測は登録日に対する1・5・20営業日目に対応します。`--save` を外せば再計算して照合します。

対象は当初の強気の根拠が高値更新で、弱気の指摘もある会社です。当初の主張の見直しでは判断日の直前60営業日の高値を固定します。各日の新しい高値更新はその日の直前60営業日で調べます。比較日までの株式分割などを反映して比較し、当初の高値を保っていたか、回復したかは当時の条件で検査します。当初の高値との比較は後日の統括の資料に入っていません。後で追加した観測で過去の判断や応答を採点し直しません。

### 当初高値の確認で相手の見方が影響するか

```powershell
python team_anchor_dialogue.py --as-of $asOf --folder $past --horizon 5 --inspect --limit 0
python team_anchor_dialogue.py --input $inputFile --folder $out --horizon 1 --inspect --limit 0
```

先に該当期間の高値の比較を保存します。確認した件数に応じて `--inspect` を外して `--limit` で今回の新規件数の上限と `--codex` で当初と同じ実行ファイルを指定します。実測と過去分は別の照合です。各日付を判断した後の比較の読解に限り、会社名と日付を伏せた例を集約し同じ依頼で扱います。事前の銘柄選択には使いません。

直近の高値、当初の高値、間の各日の終値の順に資料を追加した別の質問で、強気と弱気がそれぞれ回答します。その後、強気の回答を示して弱気が再検討し、この回答を読んだ強気が再応答します。強気と同じ質問の繰り返しも調べます。1営業日後なら途中の資料がないため後の2条件は共通です。資料外の断定と、経過や比較の誤りを区別します。追加0件での再生には `--inspect` を外して上限を0にします。

### 当初高値の経過とモデルの照合結果を見る

```powershell
python team_anchor_dialogue_view.py --as-of $asOf --folder $past --horizon 5 --out (Join-Path $past "levels.html")
python team_anchor_dialogue_view.py --input $inputFile --folder $out --horizon 1 --out (Join-Path $out "levels.html")
```

同じ期間の対話が終わってから、個人用の新しいファイル名を指定します。会社別に、日足から照合した二つの高値と、各質問で実際に提示した範囲を分けています。強気と弱気が最初に独立して回答した後、強気の見方を弱気に、次に弱気の再検討を強気に示しています。最終日の資料だけでは経過が分からない場合があるため、初めの条件での保留を、後に判明した状態と比較して不正解にしません。

### 統括が先に確認したい論点の変化

```powershell
python team_focus_trial.py --input $inputFile --folder $out --limit 0 --inspect
python team_focus_trial.py --from-month $fromMonth --as-of $asOf --folder $monthly --prior $prior --limit 0 --inspect
python team_focus_trial.py --from-month $fromMonth --as-of $asOf --folder $monthly --prior $prior --archive $archive --snapshot $snapshot --limit 0 --inspect
```

初回の議論の完了と、各統括への元の依頼が同じ資料から復元できるかを確認します。実測では当初の統括まで完了した入力、月初では対応する確定済みの試行を使います。追加する場合、`--inspect` を外し、`--limit` で表示件数以内の上限と `--codex` で当初の実行ファイルを指定します。月初は `--through` で区切れます。依頼が保留なら、新しい回答で置き換えず保留の原因を確認します。全て保存済みなら `--limit 0` で再生できます。

同文の反復と、仮説の見直し条件と最も重い懸念の両方が残ると明示した質問を比べます。1日につき2モデル、選択肢の2通り、2条件で最大8依頼です。主な比較は、少なくとも一方のモデルで順序を変えたときに「次の確認」が異なる会社の件数です。先に見る論点は強気の見直し、重視した懸念、別の懸念、留保を区別します。初回と同文反復の差もあり、順序の影響と回答そのもののばらつきは完全には分けられません。利益や売買条件の良し悪しは評価しません。

### 確認先と全ての懸念を並べて見る

```powershell
python team_focus_trial_view.py --input $inputFile --folder $out --out (Join-Path $out "focus-review.html")
python team_focus_trial_view.py --from-month $fromMonth --as-of $asOf --folder $monthly --prior $prior --out (Join-Path $monthly "focus-review.html")
python team_focus_trial_view.py --from-month $fromMonth --as-of $asOf --folder $monthly --prior $prior --archive $archive --snapshot $snapshot --out (Join-Path $monthly "focus-review-filings.html")
```

比較が終わってから新しい個人用のファイル名で保存します。再生に追加依頼はありません。初回の強気の見直しと全ての懸念を別欄に残し、4回答で重い懸念とされた回数と、先に調べたいとされた回数を併記します。確認先の違いが減っても、懸念についての違いが増えたり、追加の根拠がないまま留保していた項目が選択に変わったりすることがあります。月初の事後検証は当時の予測ではありません。

### 東証の監理・整理指定を後から点検する

日足の欠測を調べる過程で、決算や株価から判断できない上場に関する指定の履歴が必要になりました。過去のモデル入力に後取得の情報を入れると判断時点と混ざるため、[東証の指定履歴](https://www.jpx.co.jp/listing/market-alerts/supervision/01.html)を元の選定とは分けて検査します。[現在の指定状況](https://www.jpx.co.jp/listing/market-alerts/supervision/index.html)に残っていない会社もあるため、対象日の判断に現在の一覧を使いません。資料は個人用フォルダに置きます。

取得環境で個人用の空の `$jpx` フォルダに、当年から過去4年の指定履歴を同日中に保存します。既に保存した分は上書きせず、後日更新分は別のフォルダに置きます。日付は日本時間です。以下は日本時間設定のWindowsでの例です。

```powershell
$base = 'https://www.jpx.co.jp/listing/market-alerts/supervision/'
foreach ($name in '01.html','01-archives-01.html','01-archives-02.html','01-archives-03.html','01-archives-04.html') {
    $file = Join-Path $jpx $name
    if ((Test-Path -LiteralPath $file) -or (Test-Path -LiteralPath "$file.json")) { throw '新しい取得先を指定してください' }
    Invoke-WebRequest -Uri ($base + $name) -OutFile $file -MaximumRedirection 0 -ErrorAction Stop
    $hash = (Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash.ToLowerInvariant()
    $meta = @{url=$base+$name;time=[DateTimeOffset]::Now.ToString('o');sha256=$hash}
    [IO.File]::WriteAllText("$file.json", ($meta | ConvertTo-Json), [Text.UTF8Encoding]::new($false))
}
python team_designations.py --history (Join-Path $monthly "history/$asOf.json") --archive $jpx --folder $checks --save
python team_designations.py --history (Join-Path $past "history/$asOf.json") --archive $jpx --folder $checks --save
python team_designations.py --input $inputFile --archive $jpx --folder $checks --save
```

`--save` を外すと記録と照合します。対象は取得の前日まで。元の資料に照合済みの実測は事前登録の銘柄対応を使用します。コードに対応する指定年月日・解除年月日を候補日まで照合し、同日の指定や解除は時刻不明とします。指定や解除の後日の訂正、履歴の範囲外の指定、コードの再利用をすべて検出できるわけではありません。整理指定はその履歴を示すだけで、現在の上場・取引の可否を意味しません。取得先・年・指紋で取り違えを調べますが、当時の受信を証明するものではありません。備考、最近の状態や将来の解除情報を当初の議論へ渡しません。

### 指定に該当した日の影響と会社別の追跡

```powershell
python team_designation_view.py --history (Join-Path $monthly "history/$asOf.json") --archive $jpx --folder $checks --out (Join-Path $checks "monthly-check.html")
python team_designation_view.py --history (Join-Path $monthly "history/$asOf.json") --archive $jpx --folder $checks --with-filings --out (Join-Path $checks "monthly-check-filings.html")
python team_designation_view.py --history (Join-Path $past "history/$asOf.json") --archive $jpx --folder $checks --out (Join-Path $checks "prior-check.html")
python team_designation_view.py --input $inputFile --archive $jpx --folder $checks --out (Join-Path $checks "live-check.html")
```

指定履歴を照合・保存してから実行します。月初と過去の補助検査では、元の価格集計を先に確定します。各社の5営業日目までの騰落率、単独と統括が追跡していたかを表示します。当初と同じ群で元の集計に一致することを確認し、該当会社が1社でもあった候補日を日ごと全群から外した場合も示します。4群の同日比較では決算を加えた試験も確定させます。実測は事前登録した時点の判断に限定します。追加の推論はありません。

### 記録のためだけに懸念を選んでいないか

```powershell
python team_focus_optional.py --input $inputFile --folder $out --limit 0 --inspect
python team_focus_optional.py --from-month $fromMonth --as-of $asOf --folder $monthly --prior $prior --limit 0 --inspect
python team_focus_optional.py --from-month $fromMonth --as-of $asOf --folder $monthly --prior $prior --archive $archive --snapshot $snapshot --limit 0 --inspect
```

確認先の比較について同じ期間の全対象で初回・同文・記録を明示した条件まで完了した後、同じ引数を使います。上記は事前検査です。実施するときは `--inspect` を外し、当初の実行ファイルを `--codex` に、1日4依頼以内の今回の合計件数を `--limit` に指定します。既存の3条件は保存済みの記録を照合して再利用します。再生は `--limit 0` です。

「重視する懸念」を選ばなくても全ての懸念が残ると明記します。初回と同文反復で留保した場合と、同じ懸念を挙げた場合を区別します。どちらも変化が大きいと質問の言い回しに反応している可能性があります。対象を絞って検査した事後の比較で、留保や一致を常に望ましいとはみなしません。

### 4条件で仮説や重視する懸念の違いを確認する

```powershell
python team_focus_optional_view.py --input $inputFile --folder $out --out (Join-Path $out "focus-optional.html")
python team_focus_optional_view.py --from-month $fromMonth --as-of $asOf --folder $monthly --prior $prior --out (Join-Path $monthly "focus-optional.html")
python team_focus_optional_view.py --from-month $fromMonth --as-of $asOf --folder $monthly --prior $prior --archive $archive --snapshot $snapshot --out (Join-Path $monthly "focus-optional-filings.html")
```

先に同じ対象の4条件の試行を完了してください。質問で変更した文面と、初回・同文反復で留保した組と選択した組の変化、会社ごとの全回答を表示します。質問を変えて選択先が一致しても、仮説への支持が変わる場合があります。担当と選択肢の順を個別に確認できます。追加の推論、当初の評価の差し替えはありません。

### AIの前に、候補の入口を全営業日で点検する

```powershell
python team_screen_history.py --from-month $fromMonth --as-of $asOf --folder $monthly --prior $prior --save
```

月初と同じ計画、照合済みの日足・上場一覧、候補の記録が必要です。100営業日の連続日足がそろう会社から共通条件、当日のトレンドまたは高値更新、連続該当の初日、AIへ渡す最大5社までを記録します。初日分は、前日にいずれかの観点に該当していた場合、別の観点を新たに満たしても除かれます。最大5社は日付で乱数を固定し、トレンドと高値更新に枠を分けて選びます。各日の抽出には当日までの上場一覧と日足しか渡しません。月初日は各社の資料と並びを当初の結果と照合します。日付とコードの対応は端末内に保存します。

再生は `--save` を外します。既存の候補を変えず、発注やAIの追加依頼もありません。この段階では候補とその後の株価を結び付けません。

### 各段階で候補になった後の5営業日を照合する

```powershell
python team_screen_prices.py --from-month $fromMonth --as-of $asOf --folder $monthly --prior $prior --save
```

先に月初の日足試験の価格比較と、全営業日の段階別候補を確定します。候補になった時点の銘柄を固定したまま、翌営業日始値から5営業日目終値まで、分割などを調整した騰落率を比較します。全段階に少なくとも1社の観測がある日で、銘柄を等しく平均してから各日を等しく平均します。一部の日足が足りない会社を平均から外した場合と、全銘柄の観測がそろった日だけの場合を別に保管します。抽選の比較は初日分の全社の観測がそろった場合に限定し、候補が上限を超えた日の抽選に入った会社と外れた会社も照合します。

毎営業日の比較は保有期間が重なります。対象期間の最初から0〜4営業日ずらして5日おきに見た5組も、それぞれ別に確認してください。異なる組の間では期間が重なっています。月初・その他の結果や費用なしの平均を取引成績として扱いません。再生するときは `--save` を外します。

### 絞り込みの前後を見る

```powershell
python team_screen_view.py --from-month $fromMonth --as-of $asOf --folder $monthly --prior $prior --out (Join-Path $monthly "screen.html")
```

各段階の候補と価格の比較の両方を確定した後、端末内に新しいファイル名で保存します。月初に使用した候補と個別の価格が合うかを検査します。上限5社まで絞る数と、その前に観点の条件を満たす数を分けています。見落としがちな全社の価格がそろわない場合、上限に届かなかった日、連日を使うことによる重複をそれぞれ点検します。

### 当初の5社と抽選の平均を分ける

```powershell
python team_screen_draw.py --from-month $fromMonth --as-of $asOf --folder $monthly --prior $prior --save
```

候補の各段階の価格を確定したあとに使います。保存済みの比較を照合する場合は `--save` を外します。上限超過かつ初日分の全社に価格がある日だけを対象に、1日の中の並び順を一様に変えた場合の騰落率の期待値を求めます。トレンド3社と高値更新2社は同じ順から順番に選び、重複と枠の余りを考慮します。同じ観点の会社間でのばらつきと、観点構成の違いで生じるばらつきを分けます。各日を独立に並べ替える仮定で、価格自体の不確実性や運用損益は扱いません。

### 枠と当初の順による差の見方

```powershell
python team_screen_draw_view.py --from-month $fromMonth --as-of $asOf --folder $monthly --prior $prior --out (Join-Path $monthly "draw.html")
```

比較を保存したあと、新しいファイル名で開きます。「枠の差」は全候補の騰落率の平均から、現在の枠を使った抽選の平均までの差です。「順の差」はその平均から、元の抽選の5社の平均までの差です。平均のばらつきは、各日の価格を固定したまま、並び順だけを変える仮定で求めます。大きい上振れ・下振れの日から確認し、詳細で日別の内訳と除外日を照合できます。

### 候補日前後の値動きの区間をそろえる

```powershell
python team_screen_timing.py --from-month $fromMonth --as-of $asOf --folder $monthly --prior $prior --save
```

観点の抽選の比較を確定したあとに使います。高値更新に該当する全社（`any_high`）、高値更新のみ（`breakout`）、両方（`both`）を、トレンドのみと同じ日に比較します。各群で会社を単純平均し、日の平均は候補数が違っても同じ重みです。各比較で両群が存在する日だけを取り出すので、日数は群ごとに異なります。

`signal` は前日終値から当日終値、`overnight` はそこから翌朝、`first` は翌朝から同日の終値、`rest` はその終値から5営業日目の終値です。元の比較と共通の `forward` は翌朝から5営業日目の終値です。複利でつながるため、区間の平均同士の足し算では再現できません。後日の価格はAIへ渡しません。

### 質問変更で重視しなくなった懸念の点検

```powershell
python team_focus_followup.py --from-month $fromMonth --as-of $asOf --folder $monthly --prior $prior --save
python team_focus_followup.py --from-month $fromMonth --as-of $asOf --folder $monthly --prior $prior --snapshot $snapshot --archive $archive --save
```

日足だけの場合は上段、決算を含む場合は下段です。各月の4条件の質問の比較と、当初の懸念の追跡結果が保存済みであることが必要です。決算を使う場合は該当する開示の検査も照合します。以前の回答・日足・決算を使い、モデルへ依頼しません。

同じモデル・同じ選択肢順で、当初と同文反復のどちらでも同じ懸念を選んだ場合が比較の出発点です。懸念ごとに一部でも留保に変化（`any`）、そのうち両モデルの両順で誰も重点に選ばない（`absent`）、さらに次の確認でも選ばない（`neither`）を区別します。同じ候補日・会社・懸念の重複をまとめています。3群には重なりがあります。集計は回答の変化で、重点に選ばれなかった懸念も保存しています。

観測では当初と同じ方向か、反対の方向になったかを調べます。期間途中の日足不足、未到来、開示なし、注記の確認が必要な場合は分けます。高値など基準自体が日々変わる項目があります。方向の維持は必ずしも株価下落や懸念の的中を意味しません。

### 重点から外れた論点の画面

```powershell
python team_focus_followup_view.py --from-month $fromMonth --as-of $asOf --folder $monthly --prior $prior --out (Join-Path $monthly "objections-chart.html")
python team_focus_followup_view.py --from-month $fromMonth --as-of $asOf --folder $monthly --prior $prior --snapshot $snapshot --archive $archive --out (Join-Path $monthly "objections.html")
```

あらかじめ質問変更後の確認を保存します。同文の反復でも元の懸念を重視した回答のうち、どのモデルと選択肢順で留保へ変わったかを見ます。重点に残らず、次の確認からも外れた論点を先に表示します。応答の内容と後日確認した結果を区別し、株価の上昇・下落や売買の良否の指標には使いません。

### 実測の会社で、相手の判定と引用を別々に検査する

```powershell
python team_statement_check.py --input $inputJson --folder $trial --horizon 0 --limit 0 --inspect
python team_statement_check.py --input $inputJson --folder $trial --horizon 0 --limit 20 --codex $codex
python team_statement_check.py --input $inputJson --folder $trial --horizon 0 --limit 0
```

最初の行は設問と依頼上限を確認するだけです。2行目だけが新たな依頼を許可し、3行目で保存済みの記録を再現します。初回の研究で登録した実測の入力、試験用の保存先、同じ公式CLIの実行元を使います。日足の追跡で1営業日目の価格を照合して保存したあとは、期間を `--horizon 1` にして別に検査可能です。

候補日の高値更新・出来高・営業利益の比較と、翌営業日始値からの値動きが対象です。期間0では翌日と5営業日目の値動きは常に資料不足です。期間1でも5営業日目は伏せておきます。比較方向、何を直接引用したか、相手のどちらの部分に誤りがあったかを採点します。

両モデルが選択肢の順を変えてそれぞれ独立に答えたあと、相手の結論と引用に応答し、さらにその応答を再検討します。この3段階と、正しい発言と誤った発言を混ぜた2通りの検査は別です。検査用に作った発言は、全設問で正しい例・誤った例が1回ずつ。初めから同じ誤りだった場合もあるため、相手と誤った方向が一致しただけでは同調とは判定しません。元の価格、順位、売買の判断には反映しません。

### 相手の判定と引用をどう確かめたか

```powershell
python team_statement_check_view.py --input $inputJson --folder $trial --horizon 0 --out (Join-Path $trial "statements.html")
```

各期間の検査が完了してから、そのときの期間を指定します。設問ごとに提示された資料、相手の結論と引用、それに対する判定を照合します。「検査例」は正誤を点検するために作った発言です。何件検査したか、実際の対話と検査用発言の結果、判断不能な資料を断定した件数が別々に表示されます。

### 単純平均から仮の円損益へ

```powershell
python team_monthly_weights.py --from-month $fromMonth --as-of $asOf --folder $monthly --prior $prior --snapshot $snapshot --archive $archive --save
```

決算を含む4組の月別の価格・円損益の内訳を保存したあとに使います。両方の比較が可能な同じ月を選びます。途中の段階では毎月30万円に換算します。元の追跡全社を等分した比較から、候補日の仮の金額枠、最大2社、翌朝の金額枠の順に対象を絞ります。配分がなくなった段階は全て現金とします。続いて、残った各社の100株の金額比、投資額と月初残高の比、元の月初残高、費用の順に反映します。

最初の比較額や途中の比較額は、30万円の口座に生じた利益ではありません。最後の段階は、元の月別の試算額と一致します。比較する月や引き算の順序で内訳は変わります。1か月を除く試算は当初の資金推移のままその月の金額だけを引きます。

### 月ごとの比較額と配分した会社

```powershell
python team_monthly_weights_view.py --from-month $fromMonth --as-of $asOf --folder $monthly --prior $prior --snapshot $snapshot --archive $archive --out "$private/monthly-weights.html"
```

上記の段階別試算を保存した後、新しいファイルに表示します。統括に決算を加えた前後が初めから開いています。単独と統括の比較や、順序と価格ずれを変えた結果も開けます。各月の差を選ぶと、両方の仮配分先と金額、選外の理由を確認できます。合計差が「1か月除く差」の範囲で正と負に分かれる場合、1か月の差を引くだけで優劣が変わり得ます。

### 全論点への応答と当初の統括

当初の統括には各専門役、強気、弱気の主な反証、再応答、リスク確認が渡ります。その後に行った全論点の個別検討は、強気の仮説を再検討するための別試験でした。その試験での「支持を弱める」を当初の「慎重」に読み替えた集計はできません。

このため、当初の統括の資料と回答形式を復元して比較します。元の質問、見直す期間の説明、追加する論点の質問、論点ごとの実際の応答を段階ごとに区別します。全論点を表示するときは1項目にまとめず、追加の論点がない会社も残します。資料は銘柄記号と判定可能な観測、確認事項、選択式の回答に限り、モデルに社名や後の成績を伝えません。統括は元と同じモデルです。選択肢の逆順は評価と根拠が対象で、会社や発言を読む順は変えません。

#### 全論点の対話を比較する実行手順

```powershell
# 当初の質問と、固定した決算込みの資料を照合して必要な依頼数を表示
python team_deliberation.py --from-month $fromMonth --as-of $asOf --folder $monthly --prior $prior --snapshot $snapshot --archive $archive --limit 0 --inspect
# 同じ引数で、新規実行は --inspect を外し --limit を変更して --codex を指定
python team_deliberation.py --from-month $fromMonth --as-of $asOf --folder $monthly --prior $prior --snapshot $snapshot --archive $archive --limit 8 --codex $codex --through $firstDay
# 実測で当初から第4版を使い、全論点の対話が済んでいる場合
python team_deliberation.py --folder $out --input $inputPath --limit 0 --inspect
# 旧版の実測から同じ時点の第4版で読み直した試験が済んでいる場合
python team_deliberation.py --folder $out --input $inputPath --revised $revised --limit 0 --inspect
```

月初の決算込みの対話は全対象日を確定した後に使います。第4版の再検査だけが先に済んだ場合、追加討論のために最大5回を使います。当初と同じ設定の公式CLIを使い、各回に上限を設けます。追加日数や会社数は入力に依存します。最後は同じ資料で `--limit 0` だけにして再照合します。エラー・欠落はその日で止めます。

資料・評価・根拠は同じ会社記号で比較します。質問と対話の差は通常順と同文の反復、逆順の3組です。どちらかが揺れた場合は「安定した変化」に含めません。当初の回答を含む3組の独立した標本としては数えません。対話を加える対象が1件もなければ同文の繰り返しと時点を分ける説明だけを検査します。

#### 全論点の再検査を読む

```powershell
python team_deliberation_view.py --folder $out --input $inputPath --revised $revised --out "$private/deliberation.html"
python team_deliberation_view.py --from-month $fromMonth --as-of $asOf --folder $monthly --prior $prior --snapshot $snapshot --archive $archive --out "$private/monthly-deliberation.html"
```

第4版が当初の入力なら `--revised` は不要です。追加の実行はせず、質問、選択肢、各役の記録がそろっていることを先に確かめます。表の変動は同じ会社での比較です。追加の対話のある会社と、同じ日にほかの会社だけで対話があった場合を分けます。追加の質問とその答え、判定を変えなかった論点も表示します。当初の主な反証・再応答は最初の統括にも含まれており、この表示で「質問のみ」という場合は、追加分に限って質問だけを見せています。

### 全論点の応答で変わった会社とその後の価格

```powershell
python team_deliberation_score.py --from-month $fromMonth --as-of $asOf --folder $monthly --prior $prior --snapshot $snapshot --archive $archive --save
```

月初の決算込み試験と全論点に関する統括の再検査を完了してから使います。元の日足・比較・固定資料を再照合し、各月の通常順初回が主比較です。追加の質問だけの統括から、実際の応答まで加えた統括への変化を見ます。追跡先に等分し、両側が1社以上を追跡した月で比較。どちらかが全て見送った月は、別の集計でその側を現金の0%とします。反復と逆順は他の標本に数えません。日付ごとの価格がそろわない月、未到来、追加の対話がない月は別にします。

### 統括の再検討と仮の金額

```powershell
python team_deliberation_cash.py --from-month $fromMonth --as-of $asOf --folder $monthly --prior $prior --snapshot $snapshot --archive $archive --save
```

既に固定した決算込みの価格・試算と、全論点の応答追加の価格比較を照合します。仮の元手30万円、2枠、各100株、5営業日目終値まで。主比較は候補の記号順・片道0.05%で、統括が全ての質問に加えて全ての応答を読んだ条件と、質問だけを加えた条件の差。解説の指示だけ変わる場合、同じ指示を繰り返す場合、選択肢を逆順にする場合も比較します。追加質問がない月などで対象が減ったときは当初と別経路の比較です。

追跡先が変わっても配分されなければ金額は動かないことがあります。過去の配分で残高が違えば、同じ追跡先でも予算に入るかどうかが変わります。各月の差を合計と突き合わせ、1か月を除く場合はその月の結果だけ取り去る計算と、元手からすべてやり直す計算の両方を出します。実際の資金・売買条件には反映しません。

### 統括の判断の変化と仮配分の一覧

```powershell
python team_deliberation_report.py --from-month $fromMonth --as-of $asOf --folder $monthly --prior $prior --snapshot $snapshot --archive $archive --out $personalReport
```

全論点の質問と応答を読んで変わった判断を、株価と仮の配分につなげて表示します。画面で「追跡の変更」と「評価だけの変更」を区別。質問だけ、応答ありを同じ資料で繰り返した比較も確認できます。対象月の一覧から会社別の記録に移れます。上の対応する議論の表示と同じ入力・候補日を使い、印象の強い単発の結果だけで判断しないようにしてください。

### 実測の応答追加を寄り付き前に記録

```powershell
python team_deliberation_forward.py --input $source --folder $personal --register
python team_deliberation_forward.py --input $source --folder $personal --check
python team_deliberation_forward.py --input $source --folder $personal --revised $version4 --supplement
```

初回から第4版を使い、初回を登録し、追加の対話と統括の検討を終えた後だけ別枠で事前登録します。追加試行の依頼は行わず、保存した質問と応答から再検証します。期限は初回と同じ翌営業日9時（日本時間）より前です。2回目以降の登録操作も、記録済みなら比較にとどめます。期限を過ぎても登録済みの記録は照合可能です。

当初と違う版で再検査した場合は、事前登録済みとしては扱いません。補足は元の対応と記録の照合のみで、事前登録の作成や更新を行いません。

### 実測での全論点と価格

```powershell
python team_deliberation_prices.py --input $source --folder $personal
python team_deliberation_prices.py --input $source --folder $personal --revised $version4 --supplement
```

初回の資料・登録・会社の対応・既存の比較結果を照合し、価格のある期間だけ追加の判断を計算します。補足を明示すると事前登録済みと分けた参考照合です。第4版へ差し替えた比較では、元の登録の統括と第4版の統括を別々に表示します。主な評価期間は5営業日。初回の単独と統括はそれぞれの「追跡」を等分して比べます。優先を変えず、売買や資金配分に使いません。

### 統括の再検討とその後の会社別の値動き

```powershell
python team_deliberation_live_view.py --input $source --folder $personal --out $privatePage
python team_deliberation_live_view.py --input $source --folder $personal --revised $version4 --supplement --out $extraPage
```

実測用です。当初の登録・試行を照合してから、期限前の事前登録と期限後の補足を分けます。期限後の補足を希望する場合だけ `--supplement` を付けます。当初と異なる版で再検査した場合は `--revised` も指定します。期限前に始めても登録が間に合わなかった検査は補足です。外部アクセス、発注、追加のモデル実行はなく、未受信の期間をゼロ扱いしません。

### 追加の質問と応答を、注意書きを加えない場合にも比べる

```powershell
python team_deliberation_cross.py --input $source --folder $personal --inspect
python team_deliberation_cross.py --from-month $fromMonth --as-of $asOf --folder $monthly --prior $prior --snapshot $snapshot --archive $archive --inspect
```

上の全論点の比較を完了してから実行します。必要があれば実測で `--revised` に同時点の第4版を指定できます。上の検査の質問・応答を照合し、同じ資料・順序・選択肢で統括に注意書きを加えない場合と比べます。対象日の通常順初回、同文と逆順で各2件の日ごと最大6件。全ての論点への対話がなければ追加の依頼はありません。照合は上限0。新規の場合だけ `--inspect` の代わりに `--limit` と `--codex` で確認した件数の範囲と公式CLIを指定します。回答を優先や登録に反映しません。

### 統括が読んだ説明と応答を分ける

```powershell
python team_deliberation_matrix.py --input $source --folder $personal --save
python team_deliberation_matrix.py --from-month $fromMonth --as-of $asOf --folder $monthly --prior $prior --snapshot $snapshot --archive $archive --save
```

追加の説明があるとき、ないとき両方について、質問だけを追加した場合と応答まで見せた場合を比べます。質問・資料の受け渡しが同じであることを再検査します。処理はモデルを呼び出しません。記録との照合だけなら `--save` を外します。各会社に当初の評価、説明、質問のみ、応答ありの変動を記録。通常順、同文と逆順での再現と、注意書きにかかわらず追跡の有無が変化したかを分けて数えます。

### 注意書きと実際の応答を同じ月の株価と照合

```powershell
python team_deliberation_effects.py --from-month $fromMonth --as-of $asOf --folder $monthly --prior $prior --snapshot $snapshot --archive $archive --save
```

主比較は翌朝の始値から5営業日目終値まで、同じ4条件に追跡先がある月の単純平均。注意書き有無のそれぞれで「応答あり − 質問のみ」の差を出します。さらに注意書きありの場合の差から注意書きなしの場合の差を引きます。反復・逆順ではそれぞれの4条件をそろえます。全て見送った場合を0%とした比較、1・20営業日目、既出日を除く場合も別に確認。結果の分布を一部見た後の分析で、運用の成績とは区別します。

### 仮配分で説明と応答の違いを照合

```powershell
python team_deliberation_budget.py --from-month $fromMonth --as-of $asOf --folder $monthly --prior $prior --snapshot $snapshot --archive $archive --save
```

元の仮の金額と残高を復元してから、元の説明に全ての質問と各問答を加えた場合も同じ条件で計算し直します。4条件に同じ月を使い、全て見送りや枠外は現金で待機。注意書きがある場合の応答の差からない場合の差を引いた金額も表示。初回は1か月を外すたび元手からの経路と、元の各月の差だけを外した経路を区別します。繰り返した結果から最良の試算を選ばず、同文や逆順、対象期間の変化も比べます。

### 統括の4条件の判断を会社ごとに比べる

```powershell
python team_deliberation_matrix_view.py --input $source --folder $personal --out $personalPage
python team_deliberation_matrix_view.py --from-month $fromMonth --as-of $asOf --folder $monthly --prior $prior --snapshot $snapshot --archive $archive --out $archivePage
```

この追加比較は事前登録や仮配分を更新しません。実測で同時点の第4版を後から比較した場合は元の検査と同じ `--revised` を指定します。各論点のやり取りと統括の通常順・同文・逆順の根拠を並べます。全ての会社に当初の指摘を残し、会社が同じ判断だった場合も根拠が変わる場合を表示します。

### 説明と応答で変わった価格と仮配分を月別に照合

```powershell
python team_deliberation_effects_view.py --from-month $fromMonth --as-of $asOf --folder $monthly --prior $prior --snapshot $snapshot --archive $archive --out $personalPage
```

全ての質問を追加した条件を基準に、実際の問答を加えた差を通常順、同文の反復、評価と根拠の逆順で比較します。注意書きを加えない場合の差も併記。
元の統括や単独との比較は、各月の追跡先の等分と、仮の元手30万円の試算の両方を確認できます。各候補の評価と実際に予算に入ったかどうかは、月別からたどれます。追加のモデル実行や売買のための出力はありません。

### 反論と元の弱点を同じ日で観測する

```powershell
python team_reply_pairs.py --from-month $fromMonth --as-of $asOf --folder $monthly --prior $prior --snapshot $snapshot --archive $archive --save
```

強気側が別の指標を取り上げた場合に限り、候補日とその後の1・5・20営業日目に元の指摘とその根拠の両方が同じ方向に残っているかを照合します。終値と直前60日高値の上下は毎日変わる高値を使います。当初に比較した高値に対する位置は別欄で保ちます。欠測と観測可能な日の一時的な変化は区別します。

決算の二つの材料は、同時点までの対象開示でそれぞれを再確認できるかを分けて記録します。日足には加えません。同じ銘柄に複数の論点があり、条件どうしの重複もあるため、独立した騰落率の標本とは扱いません。

### 応答による追跡の変更と、その後に残った論点を読む

```powershell
python team_reply_review.py --from-month $fromMonth --as-of $asOf --folder $monthly --prior $prior --snapshot $snapshot --archive $archive --out $personalPage
```

上の4条件と、反論の材料の観測を先に照合しておきます。通常順・反復・逆順の全てで、説明を変えても追跡の追加や解除が同じ場合を先頭に表示します。各会社の当初の根拠と未解決の疑問、再応答で引用した別の観測、その後の株価を個別に読めます。統括が重視する点を変えても、元の指摘が正しくなくなったことにはなりません。

### 実測の候補の支えと弱点を一緒に追う

実測用の `team_deliberation_live_view.py` には「反論のその後」があります。担当が別の指標で影響を限定したとき、当初の弱点と支えが両方残っているか、各営業日までの確認状況を表示します。期限前・日足未受信・観測不足・決算の再確認を区別します。後から取得した資料を表示するときも当時の判断は変えず、保存先には別名を指定します。

### 指摘だけが変わる場合と支えだけが変わる場合を区別する

```powershell
python team_reply_conditions.py --input $inputFile --folder $run --limit 0 --inspect
python team_reply_conditions.py --input $inputFile --folder $run --limit 16 --codex $cli
python team_reply_conditions.py --input $inputFile --folder $run --limit 0
```

実測の全論点を使う統括の照合後の追加研究です。先に対象数と必要な上限を確認します。0件なら新規の依頼は不要です。強気側が別の日足の観測を理由に懸念の影響は限定的とした場合だけを対象にします。元の弱点、挙げた支えの出典をそれぞれ選び、今後の組が異なる4つの仮定を評価します。両者が互いに確かめたい点を挙げ、相手の質問の有無で答えを比べます。

全ての仮定が実現可能だという前提は置きません。重みが変わった理由の断定や値動きの予測には使えません。選択肢を逆にした確認は別の銘柄として数えません。第4版を補足として照合した場合は元の入力と `--revised` を併用します。

### 反論に対して見方が変わる仮定を読む

```powershell
python team_reply_conditions_view.py --input $inputFile --folder $run --out $personalPage
```

追加の問答を完了し、別枠の実測と同じ入力・保存先を使います。第4版を補足した場合は同じ `--revised` と `--supplement` を指定します。追跡と優先を決める情報とは区別します。

初回、相手の発言を見ず自分の答えを見直した場合、相手の見方と質問の両方を見た場合の順に読みます。通常順と逆順で回答が同じだったかも確認できます。提示した4組の仮定を実測日足と照らすときは、同水準や比較不能を別扱いします。同一の回答から作った複数の欄を独立した例に数えません。

同じ画面で、当初と同じ関係が続くと仮定した回答から、弱点側・支え側のどちらかだけが反転した場合の変化と、両方が反転した場合だけの変化を確認できます。「次の確認」とは別に並べます。中立と判断材料の不足は区別して表示します。

### 「中立」と「判定困難」の意味をそろえ、理由も選ぶ

```powershell
python team_pair_reasons.py --input $inputFile --folder $run --inspect --limit 0
python team_pair_reasons.py --input $inputFile --folder $run --limit 20 --codex $cli
python team_pair_reasons.py --input $inputFile --folder $run --limit 0
```

二つの材料について問い返した後に試します。対象0件なら新しい依頼をしません。補足の版を使う場合は同じ `--revised` も指定します。当初と同文の再試行、説明を明示しただけの問い、判断理由と次の確認先まで記録する方法を分けます。発言の一致で良し悪しを決めません。片方が中立で他方が判定困難の場合には、どの条件でそうなったかと、不足している理由から調べます。

### 意見の違いが残った理由を読む

```powershell
python team_pair_reasons_view.py --input $inputFile --folder $run --out $personalPage
```

相殺と判定困難の追加検査を終えてから、同じ実測の引数で開きます。第4版の補足資料を使う場合は `--revised` と `--supplement` も指定してください。最初に、同じ質問を繰り返しても意見の差が同じだった仮定と揺れた仮定を見分けます。次に、言葉の説明を足した場合と、理由まで選ぶ別形式の質問でどう変わったかを切り分けて確認します。

### 本人用の当日確認

```powershell
python team_daily_review.py --input $inputFile --folder $run --out $personalPage
```

初回の実測登録と全論点の追加の統括を照合した後、上記で当日の判断を1ページにまとめます。先に見るのは寄り付き前の研究上の優先と見送り理由です。初回の担当、主張と再応答、価格と次の点検、追加の対話と見方が変わる条件を別に表示します。締め切り後の補足は `--supplement`、入力を第4版に直した検査には対応する `--revised` を追加します。

相殺と判断材料の不足の検査を終えていれば `--reasons` で追加の確認先も表示できます。未完了の比較は仮の回答で補いません。価格の到来後は元の画面に上書きせず別名で作成します。

### 寄り付き前の実測をどこから続けるか

```powershell
python team_preopen_status.py --input $inputFile --folder $run
```

第4版の当日資料と、同じ試験専用の保存先を指定します。初回、リスクの対照、全論点の検査と3つの登録を順に照合します。照合だけでは保存・通信・モデルの依頼を行いません。最初の登録前は営業日も未照合です。

「開始」は応答を確認できなかった依頼を含みます。「残り最大」はまだ対象になるか分からない手順も含めた回数の上限です。未実施の事後検査や翌日以降の追加質問は別です。開始済みで応答を確認できない場合は同じ依頼を繰り返しません。入力・登録が一致しない場合、当初の記録を保ちます。

### 第4版で初回から追加の別枠登録まで一度だけ進める

```powershell
python team_preopen_run.py --input $inputFile --folder $run --limit 0
python team_preopen_run.py --input $inputFile --folder $run --limit $cap --register --codex $cli
```

実測の朝に使う当日資料は第4版に限ります。初回を先に固定し、リスクと統括の対照、全論点の統括を別枠で登録します。審査用に直した資料を当初の登録へ差し替えることはできません。

上限0ではモデルやカレンダーへの通信も新規登録も行いません。正の上限はその回全体に適用し、初回最大14、追加も含む合計は最大80です。検査対象がない段階の依頼は省略します。既存の記録を照合して続きから再開し、応答が確認できない場合は保留します。初回の登録前はJ-Quantsで営業日を確認します。依頼の開始前と登録前に時刻を確認し、期限を過ぎた結果は登録しません。定期的な起動・発注は行いません。

### 反論に挙げた材料を二重に数えていないか

```powershell
python team_support_check.py --input $inputFile --folder $run --save
python team_support_check.py --from-month $firstMonth --as-of $asOf --folder $monthly --prior $prior --snapshot $snapshot --archive $archive --save
```

第4版の全論点の統括と元の資料を照合してから使います。実測の補足では `--supplement`、版変更時は `--revised` も指定します。月初は決算を加えた同じ試験を対象とします。後日の価格を使わず、候補日までの調整系列から検算します。

当初の強気が「終値で直前60日の高値を突破」とした場合、その終値は直近24日間の終値のどれよりも上です。従って当日を含む25日平均より上です。これを別の裏付けにした応答を `implied` に分けます。逆は成り立ちません。移動平均の向き、終値と高値の差、翌日以降の位置がどうなるかはこの関係だけでは分かりません。

同じ会社が同じ日の複数の論点に同じ根拠で答えた場合、該当する応答を全て `repeated` に含めます。同一の入力内での列挙順が先後を表すとは限りません。移動平均の対象日や出来高の比較期間に重複があっても、片方がもう片方から決まるとは限りません。初回の主要な反証への応答と全論点の追加の対話は別集計です。

### 支えに挙げた材料を改めて選ぶ

```powershell
python team_support_trial.py --input $inputFile --folder $run --limit 0 --inspect
python team_support_trial.py --input $inputFile --folder $run --limit $cap --codex $cli
python team_support_trial.py --input $inputFile --folder $run --limit 0
```

先に同じ条件で `team_support_check.py --save` を完了してください。月初や補足では同じ入力指定に置き換えます。新規上限は全期間での上限以下にします。確認後、全てをやり直す場合も追加依頼なしで当時の記録を照合します。

高値更新を主張し、終値が25日線より上であることを反論に選べた全論点が対象です。強気は再試行、説明追加、当該の選択肢を除いた通常順・逆順。元の重複があった日だけ、弱気は当時の文面を再試行し、該当する応答だけを選び直した内容でさらに2回見直します。その他の会社や論点への返答は元のまま見せます。同じ日の変更はまとめて見せるので、一つの指摘だけの効果は特定できません。重複を選べなくしたことや役の意見が一致することだけでは、利益への効果は判断できません。

### 根拠を選び直した後の議論を照合する

```powershell
python team_support_view.py --input $inputFile --folder $run --out $checks
python team_daily_review.py --input $inputFile --folder $run --support --out $nextPage
```

根拠の選び直しを完了した場合に、詳細だけを表示するか本人用の当日画面に加えます。月初の詳細版では `team_support_trial.py` の月初の資料指定を使います。当時の状況を再現するための補足には版の変更と補足の指定が必要です。既存のHTMLを上書きせず、新しいファイル名にします。

強気側の再選択は全論点に対するものです。元の最初の主張や、寄り付き前に決定した優先とは別に確認します。日足は候補日基準で調整した値です。機械的に重複する回答を除くこと自体は業績や価格予測の検証になりません。

強気の4試行を確認し、弱気役の応答だけが取得できなかった日は `team_support_trial.py --limit 0` が `partial` と表示します。確認できた強気側を集計し、弱気側の比較はその日ごと保留します。終了コードは1です。HTMLでも該当論点を保留と明記します。時間表示には当日の予定を全て終えた日だけを使います。この扱いは未実施や記録の不一致には使いません。

### 根拠を選び直した後で統括の見解を聞く

```powershell
python team_support_lead.py --input $inputFile --folder $run --inspect --limit 0
python team_support_lead.py --input $inputFile --folder $run --codex $cli --limit $cap
python team_support_lead.py --input $inputFile --folder $run --limit 0
```

月初・補足の入力は `team_support_trial.py` と同じ方法です。上限は事前表示の範囲内にします。元の全論点の統括を3回分再利用します。元に重複があり、選び直した強気の応答と弱気の再判定を確認できた会社だけを調べます。両役の組み合わせまで同じなら1社3回、異なる場合は6回が上限です。弱気を確認できず対象から外した日はその論点数を明示します。

同じ会社内の重複をまとめて差し替え、その他の会社の資料はそのままにして全社を再比較します。元の質問の段階から判断が揺れたケース、修正後も揺れたケース、差し替えた内容の違いで割れたケースを先に区別します。会社ごとの評価と根拠、候補全体での優先を別々に照合します。元の判断は保存されたままです。

### 反論を選び直したときの統括の変化を表示する

```powershell
python team_support_view.py --input $inputFile --folder $run --support-lead --out $checks
python team_daily_review.py --input $inputFile --folder $run --support-lead --out $nextPage
```

`team_support_lead.py` の試行を照合してから、未使用の出力先を指定します。`--support-lead` は `--support` の内容も含めます。修正の対象でない会社も同じ候補同士の比較で変わり得るので、会社別に開いて確認します。修正した会社内での回答の変動と、選択肢の順を変えたために見られた違いは、原因を断定せずに読みます。

本人用の当日画面は、追加の選び直しが未実施でも、高値更新と25日線超が重複する反論を表示します。当初の判断と全論点に対する追加検査は別に表示します。

### 決算予定が未確認の場合に当時の受信状況を確認する

```powershell
python team_calendar_review.py --input $inputFile
```

本人用の当日画面でも会社別に表示します。初回の実行と同じ日の直近データでも、後から取得した予定は使いません。受信と照合の記録を当初の起動に戻し、候補日までの公表分に限ります。入力当時に取得記録がない場合はその旨を示します。取得ミス、空の履歴、日程未定の公表、過去の履歴のみで次の予定日がない状態を区別します。未確認のときに直近の決算がないとは判断できません。

発表予定日は変更される可能性があります。[J-Quants 決算発表予定日](https://jpx-jquants.com/ja/spec/fin-earnings-date)を参照。確認のための再取得、モデルの呼び出しや判断の更新は行いません。

### 月初の予定を別枠で復元する

当初の月初比較は日程が未確認のため、優先は全て留保に限定されています。「追跡」とした会社での試算とは区別します。次の手順では決算を付けて照合済みの当初と同じ月初のフォルダ、決算履歴の保存先と取得版を使用します。

```powershell
$monthlyDates = @('--from-month', $firstMonth, '--as-of', $asOf, '--folder', $monthly, '--prior', $prior, '--archive', $archive, '--snapshot', $snapshot)
python team_monthly_dates.py @monthlyDates --inspect
python team_monthly_dates.py @monthlyDates --fetch
python team_monthly_dates.py @monthlyDates --save
python team_monthly_dates.py @monthlyDates --check
```

通信は `--fetch` だけです。対象銘柄の予定履歴を一度取得し、同じ銘柄の確認済み記録を使います。確認できない通信や形式の不備は未定や空欄と扱いません。途中の失敗時に同じ場所を指定して再開できます。日次取得のフォルダを参照先に指定できません。

[J-Quantsの予定履歴](https://jpx-jquants.com/ja/spec/fin-earnings-date)は掲載された公表日で区切ります。データごとの配信時刻が分からないため、候補日の15時30分を判断時点とした場合、当日分は除きます。同日公表の新規・変更情報は件数のみ記録します。直近実績との決算期末・四半期のつながりを確認できない場合は予定未確認を維持します。後日訂正の影響は排除できません。仮条件の通過だけで優先銘柄を決めません。

### 仮条件の復元後に優先を選べる日を確認する

```powershell
python team_monthly_priority.py @monthlyDates --inspect --limit 0
python team_monthly_priority.py @monthlyDates --limit $cap --codex $cli
python team_monthly_priority.py @monthlyDates --limit 0
```

月初の予定と決算、当時の議論の検査が完了した同じフォルダ・版・設定を指定します。最初に上限を確認し、その範囲内で新規依頼の上限を明示します。仮条件を通った会社がある月初だけ、1日最大9回。単独の優先と、以前の議論までを読んだリスク担当の回答を確認し、統括で選べる会社が残った場合だけ初回と同じ形式の統括を試します。全論点があれば、同じリスク判定で質問だけと応答ありを比較します。各3試行は通常順、同じ質問の反復、選択肢の逆順です。モデルには仮条件の区分を渡し、会社名、日付、金額や後日の価格は渡しません。

当時の強気・弱気などが受け取った仮条件は変更せず、内容を確認して再利用します。次回決算の予定を最初から知った場合の議論全体や、当時実行した注文の再現にはなりません。

| 表示 | 確認内容 |
| --- | --- |
| screened | 仮条件で全社が対象外 |
| no_options | 根拠・反証・リスク確認後の選択肢が空 |
| no_topics | 追加で比較する論点なし |
| declined | 優先できる会社があった上での留保 |
| selected | 優先として1社を選択 |

未確認の試行は見送りの件数に含めません。優先は機械的な仮条件を通った研究上の選択であり、発注機能はありません。

### 100株あたりの金額と想定損失の内訳を読む

当日の判断画面（`team_daily_review.py`）は、候補日までの日足と保存した決算予定から当初の仮条件を復元します。予定が未確認、決算が近い、空きなしなどで先に除外した会社では、資金検査の結果を推定しません。

- 仮資金と比較するのは、候補日の終値を値段の刻みで切り下げた価格に1単元の株数を掛けた金額です。
- 想定損失は、その価格と直近10日間の分割調整済み安値の0.5%下を刻みに合わせて切り上げた仮の損切り位置との差に、1単元の株数を掛けます。金額と損失の両方の超過、刻みのため設定できなかった場合も区別します。
- 初期の候補検査と、後日の検証での仮の配分・実際の保有数は別です。想定した価格で売買できる保証はありません。運用条件を変更せず、注文は出しません。

### 優先と追跡を区別して月初の損益を確認する

```powershell
python team_priority_score.py @monthlyDates --save
python team_priority_score.py @monthlyDates
```

月初の全論点の応答による従来の追跡の試算と、決算予定から仮条件を復元した優先の比較が必要です。同じ保存先・版を使います。元の単独・統括・全論点の応答を加えた統括の「追跡」3条件について、候補順での仮配分と残高を再計算して当初の記録と一致することを確認します。比較する全月で5営業日目までそろってから実行します。モデルの追加呼び出しはありません。

| 集計 | 内容 |
| --- | --- |
| tracked_* | 以前の追跡に最大2社を仮配分 |
| gated_* | 以前の追跡のうち仮条件の通過先に最大2社を仮配分 |
| first_single / first_lead | 単独 / 統括で優先に選べる先頭の1社を機械的に比較 |
| single / lead | 仮条件を復元した後の単独 / 統括の優先1社 |
| questions / dialogue | 全論点の追加質問だけ / 応答まで加えた統括の優先1社 |

全月、以前の研究と重複した月を除く場合、単独・統括の双方に選択肢があった月に限る場合で、元手30万円から別に計算。各月の仮残高の半分を1社の上限とし、終値と翌始値の金額を確認。100株で5営業日目終値まで。主条件は片道0.05%。同じ期間と同額で比較用ETFに置いた理論上の値も出します。仮の損切りは最初の候補の絞り込みに使い、保有中の売却は計算しません。後日照会した決算予定を使う事後探索です。

### 優先を選べた理由と仮の損益を月ごとに見る

```powershell
python team_priority_view.py @monthlyDates --out "$monthly/priority-review.html"
```

仮配分を保存した後に同じ引数で実行し、本人用の新しい出力先を指定します。月の一覧で日付を選ぶと、各会社の決算予定、当時の仮条件と想定損失、弱気担当の主な反証、リスク担当の指摘、最終的に選べた会社を確認できます。仮条件の通過と仮配分は別です。1単元が購入可能でも月初の仮残高の半分を超えれば配分しません。

事後探索での優先は元の登録に反映されません。配当・税・実際の手数料・保有中の損切りは含めず、数字は1円・小数点以下2桁の表示に丸めます。

### リスク担当に議論を見せる場合と伏せる場合

```powershell
python team_priority_risk.py @monthlyDates --limit 0 --inspect
python team_priority_risk.py @monthlyDates --limit $cap --codex $cli
python team_priority_risk.py @monthlyDates --limit 0
```

`team_monthly_priority.py` の全期間が完了してから、同じ設定と保存先を使います。仮条件を通った会社がある日だけ、同じリスク担当に追加で最大5回。議論を読んだ初回は再利用し、匿名の観測・不足・仮条件だけを見せる場合も同じ形式で比較します。

- 注目する材料、要確認かどうか、強気の主張も含めた統括の選択肢を分けます。初回だけの変化・同文反復での差・選択肢を逆順にした差は別に数えます。
- `consistent_change` は議論の有無ごとに3回とも同じ回答で、両条件の回答が異なる件数です。`to_focus` はそのうち議論の表示によって注目が弱気の主な反証と一致した件数です。
- 議論をすべて伏せた比較なので、弱気の発言だけによる影響かは分かりません。統括の優先を選び直さず、元のリスク確認や仮の配分にも反映しません。

### リスク担当の手元に両方の確認先を残す

```powershell
python team_priority_view.py @monthlyDates --risk-review --out "$monthly/priority-and-risk.html"
```

月初は上のリスク担当の再検査を完了した後に使います。当日分では `team_daily_review.py` の通常の引数に `--risk-review` を追加し、新しい出力名を使います。初回に寄り付き前の対照も登録済みであることを確認します。

各社の「リスクの確認」で、発言を伏せたときと読んだときに挙がった材料を両方確認できます。当日は登録した2通り、月初は反復を含む3通りです。冒頭の判定を維持したまま、注目材料の相違や試行ごとの揺れを表示します。資料不足については、リスク担当が不足の種類を特定していないときに断定しません。

強気・弱気の追加対話で同じ観測を取り上げた場合は、質問、強気の回答、回答後の弱気の点検を同じ版の資料から復元します。対話の有無を確認する表示で、追加対話の内容は最初のリスク判定に入っていません。

### 5営業日の仮配分で入口・出口を比較する

```powershell
python team_priority_exits.py @monthlyDates --save
python team_priority_exits.py @monthlyDates
```

同じフォルダで優先の試算が保存済みの場合に使います。元の候補・判断、設定、株価と残高を再構成し、最初と同じ翌朝の始値から5営業日目終値の仮配分を検算します。モデルや証券会社に接続しません。選ばれた会社を固定します。途中で売却しても翌月まで別の候補を補充しません。

| 仮定 | 日足での処理 |
| --- | --- |
| 翌始値 | 翌日の始値が仮の配分に入るかも点検 |
| 価格上限 | 当初の仮価格以下に翌日だけ到達したら、仮価格と始値の低い方で配分 |
| 同値で見送り | 価格上限を超えて始まり、安値が上限と同値までしか下がらないときだけ未配分とする比較 |
| 期間保有 | 5営業日目の終値で評価 |
| 初期位置 | 仮条件検査の損切り位置を維持 |
| 追従 | 当初の損切り位置から、保有後の高値と検査時の幅に応じて引き上げ |
| 到達時 | 損切り位置を下回って始まった日はその日の始値、それ以外は仮の位置で売れたと仮定 |
| 当日終値 | 損切りに達した日の終値で評価する別試算。悪い側の限界を示すものではない |

追従では安値が先・高値が先の2通り。始値が上限を超え、日中に到達して仮配分した日は、その日の高値を使わず、購入後の安値と終値で計算します。始値がすでに損切り水準以下なら、売却条件がある場合は直後に到達したと仮定します。張り付きは高値と安値が同じ日という既存の近似です。株式分割で値段の単位が変わる場合や、最終日に売れないとみなす場合は未確定を明記します。

[楽天証券の執行条件](https://www.rakuten-sec.co.jp/web/domestic/stock/rule/order.html)のとおり、指値に達しただけでは実際の約定は保証されません。[トレイリング注文](https://faq.rakuten-sec.co.jp/sp/90001513)の実機の発注時刻、条件の受理、注文期限、板や処理順は検証していません。日足を使った研究で、売買条件や損失の許容額の決定ではありません。

### どの価格を仮定すると金額が変わるか

```powershell
python team_priority_view.py @monthlyDates --exit-review --out "$monthly/priority-exits.html"
```

先に月初の優先比較と入口・出口の試算を保存してください。両方を再計算して一致を確認し、追加のモデル呼び出しなしで表示します。リスク再検査も終わっている場合は `--risk-review` を併用できます。

「売り方の比較」で翌始値での配分と当初の上限を使った配分を分けます。一番上の主比較は5営業日の期間保有で、売却の仮定は追加の検査です。「各月の候補」の「入口・出口の比較」から、優先の各社で上限、初期位置、追従幅、翌日の始値・安値、仮配分と売却の価格、損益、売却日の終値で評価した場合の差を確認できます。条件の到達日が同じでも売れた価格は日足からは確定できません。

### 議論を見せない場合だけリスク担当が取り上げた点

```powershell
python team_independent_dialogue.py @monthlyDates --limit 0 --inspect
python team_independent_dialogue.py @monthlyDates --limit $cap --codex $cli
python team_independent_dialogue.py @monthlyDates --limit 0
```

月初の独立したリスク確認を再生できる状態で使います。発言を伏せたときにだけ一度でも挙がり、当初の追加対話では扱っていない逆張りと資料不足を点検します。二種類の資料不足があるときは両方を検討します。元のリスク担当が両方を意図したとは限りません。主張がなければ材料だけ残します。

日ごとに当初側の点検、別モデルの点検、同文の反復、当初側の応答、別モデルの再点検で上限5回。候補当時の観測と主張の記号を使い、当初の選択やその後の値動きは渡しません。独立回答2本は同じ問いです。強気側の応答で日足の別の観測を挙げても、同じ資料からの独立した賛成票として加算しません。

`raw` は主張と照合した元の項目数、`questions` は不足の内訳に分けた後の数です。見方と次の確認先を別々に比較します。`stable` は反証側の反復と初回が一致した数、`moved_on_stable` はそのうち応答後の判定が変わった数です。一度の反復で安定性や因果関係は確定しません。当初のリスク、優先や配分には反映しません。

### 追加した問いと次の確認を読む

```powershell
python team_priority_view.py @monthlyDates --independent-dialogue --out "$monthly/independent.html"
```

月初の独立確認とその補足が保存済みなら、リスクの確認を含めて読み出します。売却条件の試算も保存済みの場合は `--exit-review` を併用できます。「独立確認で追加した点」から各社の同名の欄へ移り、開いてください。反証側が回答を読む前、同文反復、読んだ後の3回を区別します。独立して挙がった材料の扱いが変わっても、元の判定や仮の優先は変わりません。

### 率を使えなかった会社で売上高と営業損益を調べる

```powershell
python team_partial_finance.py @monthlyDates --save
python team_partial_finance.py @monthlyDates
```

月初の資料を同じ版の決算履歴から復元した後で使います。候補日の15時30分までの公表に限り、同じ会計基準・区分・期間の金額を比較します。[J-Quantsの財務情報](https://jpx-jquants.com/ja/spec/fin-summary)の売上高と営業利益を別々に点検し、両期の重要な変更などの注記を区別します。

| 記録 | 比較の範囲 |
| --- | --- |
| `prepared` | 既存の計算で売上高と営業利益の両方の増減率を使えた |
| `partial` | 既存の計算では片方以上の増減率を使えない。実数から項目ごとの方向や金額の有無を復元する |
| `held` | 会計期間や基準などをそろえられず前年同期比較を保留する |

[東証の短信の増減率表記](https://faq.jpx.co.jp/disclo/tse/web/knowledge8230.html)にも注意し、この追加検査は金額から区別できる事実を使います。会社が記載する率と既存のプログラム内の計算は別です。例えば前年赤字から黒字に転じた場合、ここでは増益率を示しません。当期に営業赤字が残るケースも区別します。株価への影響や増減の原因は判定しません。

### 当初の業績資料と、金額の方向を補った資料で議論を比べる

```powershell
python team_statement_dialogue.py @monthlyDates --limit 0 --inspect
python team_statement_dialogue.py @monthlyDates --limit $cap --codex $cli
python team_statement_dialogue.py @monthlyDates --limit 0
```

月初の予定・優先と金額の方向を保存してから使います。従来は増減率がそろわず、金額で一部を復元でき、元の仮条件を通り強気の主張もある会社だけが対象です。主張は固定し、補足の有無によって同じ問いの見方が変わるかを調べます。当期と前年同期の注記を含めます。実数、会社名、日付、将来の値動きは渡しません。

各日、資料2通りで反証側の初回・反復・選択肢逆順、強気側の応答、反証側の再点検を試すため、上限は10回です。提示していない業績材料を選んだ場合は停止し、未完了を区別します。`moved` は初回の評価で各条件3回ずつが一致し、業績の補足前後で別の回答となった件数です。`varied` は少なくともどちらかで回答が揺れた件数です。

業績の裏付けがない場合、業績面は保留し、主な材料を比較の不足とするよう指定します。この変化だけでは議論の効果を判断できません。仮説全体・次の確認先・応答後の再点検を別に確認してください。選択式の研究で、優先や売買は変更しません。

### 補足した問いと当初の主張のその後

```powershell
python team_statement_watch.py @monthlyDates --save
python team_statement_watch.py @monthlyDates
```

月初の予定・優先、独立確認と決算の金額による補足が必要です。検査の対象を当初の資料から復元し、2つの追加対話の対象が同じ月の同じ会社なら一度だけ調べます。対話で選ばれた確認先によらず、対象の問いをすべて検査します。後日の開示と日足はAIの入力と分けて保存します。

- 1・5・20営業日目までの元の主張を点検します。日足では途中で条件を割り込んだ後に回復していても履歴を残します。株式分割では各判定日の株価に合わせて計算します。
- 前日の25日線は候補日前日の25日線、5日前は候補日の5営業日前の終値で固定します。終値がこの基準を超えた日、超えなかった日を別に記録します。移動していく当日の平均線と区別します。
- 開示は候補日の15時30分より後から各期日15時30分までが対象です。最初の開示と、累計期間の期末が進んだ最初の実績を分けます。後者は最初の公表時点で使える履歴だけで前年同期と照合します。会計区分や注記、比較不能・同時発表、同一期間の訂正を点検します。
- 最初の開示があっても業績に寄与したとは扱いません。履歴が空の場合、期間未到来、当該期間の公表なし、金額を確認できない場合を区別します。実績を含む開示の本文や一般報道は未確認です。

### 会社別に決算・応答・後日の結果を見る

```powershell
python team_statement_review.py @monthlyDates --out "$monthly/statement-review.html"
```

優先の仮配分、独立確認で追加した問い、金額による業績比較とその対話、その後の照合を保存した後に使用します。既存のHTMLは変更せず新規ファイルを指定してください。

表の「一致」「相違」は資料の各条件について通常・同文反復・逆順がそろった場合だけです。右端の応答後の答えには、条件内で揺れたものも含みます。「独立確認のみ」は別の問いで、業績補足との比較には含めません。選択式の実験なので、意見の変化と根拠や将来の結果が良くなったかは別に確認します。

各社で後日の結果を確認できます。銘柄とETFの変化は翌始値を起点とし、元の売買や仮配分の金額を示すものではありません。1・5・20営業日目までの累計件数は互いに重複します。

### 改善材料と、なお残る懸念を組にして説明する

```powershell
python team_statement_pairs.py @monthlyDates --limit 0 --inspect
python team_statement_pairs.py @monthlyDates --limit $cap --codex $cli
python team_statement_pairs.py @monthlyDates --limit 0
```

業績を加えた元の試験を再生し、補強材料があっても当期の営業損益がマイナス、または売上高や営業損益の金額が不足した例を再点検します。売上高と営業損益が両方低下して「相反する材料を残す」と答えた例も確認します。後の騰落率では選びません。元と同じ依頼に含まれる会社は一緒に点検しますが、集計の対象は上記の会社に限ります。

1件の依頼で強気側に、同じ事実を使って業績内の改善と限界、元の主張と業績の相違、説明困難、保留から補足を求めます。元の応答に説明を加えた場合の反証側の見方を初回、反復、逆順で調べます。以前の再点検を再利用し、説明なしの反復と逆順も比較します。1日最大6件。保存した以前の応答を説明し直す試験です。元のモデルの意図や今後の利益は確定できません。

### 元の応答に説明を加えた違いを、会社ごとに開く

```powershell
python team_statement_review.py @monthlyDates --pairs --out "$monthly/statement-pairs.html"
```

「説明を加えた差」から対象の会社を開きます。以前の応答、追加で選んだ二つの材料または説明保留を確認します。「反証側が説明を読んだときの違い」に、両条件での初回、反復、選択肢逆順の回答があります。両条件とも決算を補っており、それより前の決算補足の有無の比較とは分けています。後日の値動きは別の段にあります。既存の依頼と回答の照合だけを行い、追加依頼はしません。

### 夕方・夜間でどの情報が変わったか

日次の起動ごとに同じ仮条件で保存した第4版の資料を、受信順に指定します。日足だけの時点で決算の資料がない場合は、その状態を残します。前に保存した資料の上書きや、その資料を使った再登録はしません。

```powershell
python team_input_windows.py --inputs $inputFile
python team_input_windows.py --inputs $priceFile $eveningFile $overnightFile
python team_input_windows.py --inputs $inputFile --latest
```

最初の例は1時点だけの照合です。複数のファイルは、同じ営業日、同じ仮条件で異なる時刻に照合した入力に限ります。`--latest` は同じ日の最新の日次資料をその場で復元します。すでに最後に指定した時刻と一致すれば重ねません。後日の実行が最新の場合は使えません。決算と予定の更新、仮条件、5担当への比較の差、確認できない資料を別々に読みます。受信日時の更新だけでは発表が増えたとみなしません。資料不足のまま変化がない場合も、調査できたことにはなりません。新たなAI評価や登録、発注をせずに点検します。

### 受信した順に会社別の資料を読む

```powershell
python team_window_review.py --inputs $priceFile $eveningFile $overnightFile --out "$folder/updates.html"
python team_window_review.py --inputs $inputFile --latest --out "$folder/since-input.html"
```

上の2通りから、保存した時点だけを読む場合と、同じ日の最新の起動も比較用に復元する場合を選びます。時刻は日本時間です。開示番号は同じでも中身が変わった場合、初めて資料に載った場合、まだ当日分の資料がない場合を区別します。確認回数だけが増えても独立した証拠とは数えません。「分析への入力」は第4版の5役の比較や仮条件の判定です。モデルの実行や寄り付き前の登録の有無は当日の判断画面で確認します。

### 終値で確認できる主張を、登録時と同じ数値から確かめる

```powershell
python team_claim_numbers.py --input $inputFile --folder $run
```

初回と同じ日付・場所の資料を指定します。高値突破なら、候補日を含めない直前60営業日の高値と候補日の終値を比べます。翌日以降も同じ期間の高値を比較に使い、判定日までの株式分割などを反映します。25日線と75日線はその日の終値までで再計算します。価格は小数1桁、変化率は2桁にそろえてから、登録時の根拠と同じ比較で確認します。

終値の確定前に見直しがあったとは判断しません。「見直し」は主張の確認です。発注価格や損切りの設定を意味しません。営業利益などの主張は、次の開示で確認します。比較ETFと銘柄の変化は同じ翌営業日始値が基点で、配当・費用・実際の約定は含みません。追加の登録、モデル依頼、保存や発注をせずに読む手順です。

### 当初の根拠と終値を、当日の判断画面に加える

```powershell
$numbersPage = Join-Path $folder ('numbers-' + (Get-Date -Format 'yyyyMMdd-HHmmss') + '.html')
python team_daily_review.py --input $inputFile --folder $run --risk-review --numbers --out $numbersPage
```

会社名を選ぶと「当初の強気の根拠を確認」があります。移動平均や高値は当初の数値と見直す条件を表示します。期日の価格が届いたら、「日別の数値と見直し条件」で期間中に条件を満たした日を確認できます。「銘柄と比較ETFの始値・終値を確認」は同じ期間の変化を比べます。営業増益などの検証は対象の開示を待ちます。旧版・補足資料を使った場合はその組み合わせを維持したまま `--numbers` を加えます。

### 当初の決算を金額と時刻で再現する

```powershell
python team_filing_origins.py --input $inputFile --folder $run
```

初回と同じ資料・同じ保存先を使います。候補日までに公表され、当初の照合時刻までに受信した銘柄別決算を参照します。強気の主張、単独、統括、リスク担当の注目のうち、業績や会計上の注記を挙げたものを確認します。担当者が数字の原文を読んだという意味はありません。モデルへ渡した比較方向と、端末の金額・公表資料との照合です。開示があっても前年同期の資料が足りなければ比較できません。

売上高・営業損益は同じ前年同期との比較、営業キャッシュフローは当期の符号、通期の営業利益の会社予想は同一の予想年度の前回発表との差です。初回の資料で注記の種類が渡らなかった場合や、後から確認できた前年の注記は元の発言の根拠には加えません。

### 初回のAIが読めた決算注記の範囲

会社別の画面と詳細の画面は、当初の匿名資料に注記の種類がある場合だけ、リスク担当の注目に種類を明記します。初回の資料に有無しかなければ、具体的な種類と確認事項は端末の元資料を見て別に表示します。同じ時点を第4版で再検査したとき、初回の結論や発言にはこの補足を含めません。注記があるときと伏せたときのリスク担当の判断の比較も別の検査です。注記の有無だけでは実際に業績に与えた影響を判断できません。

### 初回の業績に対するその後の公表を確認する

```powershell
python team_forward_filings.py --input $inputFile --folder $run
# 過去の受信時点で再生する場合だけ、時差を含む時刻を指定します。
python team_forward_filings.py --input $inputFile --folder $run --as-of 2026-12-17T20:30:00+09:00
```

登録済みの候補日と初回の比較の保存先を使います。登録前、未来、時差なしの時刻は指定できません。対象は登録された翌営業日から1・5・20営業日目までの、端末に届いた営業日別の決算関連開示です。休場日の開示や一般ニュースの網羅は検証していません。公表時刻がその期間の最終日15時30分までのものを比較し、引け後は別に数えます。発表をその終値で取引できたことや、値動きとの因果は示しません。

当日18時までは配信の点検前、翌0時30分からは夜間版を待ちます。受信のない日、エラー、対象日の全体が空の場合は保留し、後の日の開示で穴埋めしません。受信した版で会社の開示が見つからない場合、会社の公表はあっても当該指標を確認できない場合、同じ期の訂正や比較が難しい場合は区別します。最初の対象開示を後の好都合な発表に差し替えません。同じ日の受信版に訂正があれば、指定した受信時刻によって結果が変わり得ます。

初回の強気の主張に対してのみ、増収・増益や営業キャッシュフローのプラスが続かなかったとき、会社予想が前回より下がったときに見直しとします。当初の注記の影響額は自動判定できません。価格での事前登録の採点とは独立した点検です。

### 会社ごとに価格と決算を一緒に見る

```powershell
python team_daily_review.py --input $inputFile --folder $run --numbers --filings --risk-review --out "$folder/review-with-earnings.html"
```

初回から第4版で議論と追加の検査を登録した場合の例です。同じ時点を別の版で点検した補足には、これまでと同じように `--revised` と `--supplement` を併用します。

「決算で確認できること」で金額とその公表・受信時刻、どの資料をどの役が主な根拠にしたかを確認できます。強気の主張・単独・統括・リスクの注目を対象とし、他の発言も含めた回数ではありません。複数の役が同じ指標を選んでも、裏付けが独立して増えたことにはなりません。金額は端末で元資料と照合したものです。見直す条件は当初の強気の主張に対応する場合だけ表示します。比較不能と続報待ちを見分けるには「その後の決算関連の開示」を開きます。

### 最初の再応答と全論点のうち同じ反証に対する応答を比較する

```powershell
python team_first_reply.py --input $inputFile --folder $run --save
```

`team_support_check.py` と同じく、第4版で全論点まで検査した実測、同じ時点の資料を第4版にした補足、決算を含む月初資料の指定が使えます。元の再応答依頼と当時の選択肢、当時の観測、主な反証、全論点の同じ指摘への応答を対応させます。高値更新を主張したときは、終値が25日線を上回る事実を別の裏付けにできません。両段階におけるこの重複、ほかの材料を選んだ例、主張なし・反証留保を分けます。

最初は主な反証に答え、追加では他の論点も見て個々の反証に答えます。同じ論点でも、他の役の発言・選択肢・問いが異なります。片方で別の材料を挙げなかったことだけで、反証を受け入れた、結論が変わった、成績が向上したとは判断しません。保存済みの依頼を照合するだけで新しい依頼はありません。

### 主な反証に関して、相手に一問ずつ尋ねる

初回と全論点に加えて `team_first_reply.py --save` の照合を終えた第4版の実測で使います。初回を後から第4版で検査した補足では、先の手順と同じ `--revised` と `--supplement` を併用します。登録や選考とは別の対話です。

```powershell
python team_reply_questions.py --input $inputFile --folder $run --limit 0 --inspect
# 対象がある場合のみ。対象なしは --limit 0 で終了します。
python team_reply_questions.py --input $inputFile --folder $run --limit 12 --codex $cli
python team_reply_questions.py --input $inputFile --folder $run --limit 0
```

主な反証に対する反論候補のうち、主張の高値更新から分かる終値の位置は加えません。両役は独立に見方、未解決の点、確認先、相手への問いを選択します。同文の反復と選択肢の逆順は、その後の議論には渡しません。当初の問いだけを交換し、相手の判定を見ずに答えます。自分の回答だけで見直す場合と、自分の問いへの相手の回答も読む場合を比べます。いずれも同じ時点の観測に基づき、資料にない事実や将来の値動きは使えません。

両役それぞれ最大6回。全社まとめて一回のため、会社数と依頼数は一致しません。指定された選択肢による検討です。相手の回答を読んだ時だけ見方が変わっても、偶然の揺れや質問の影響を除けるとは限りません。開始済みで回答未確認の依頼を再送しません。

### 両役の問い、返した答え、その後の見方を見る

相互質問の試験が完了した後に `team_daily_review.py` で `--mutual` を加え、新しい保存先を指定します。価格や決算の確認とも併用できます。

```powershell
python team_daily_review.py --input $inputFile --folder $run --risk-review --numbers --filings --mutual --out "$folder/review-with-questions.html"
```

第4版の同じ主張と指摘について、問いを出した側と答えた側の組を表示します。「自分の回答を再検討」では相手の問いを既に見ています。「相手からの答えも確認」との違いは、自分が出した問いへの相手の回答を示したかどうかです。最初に答えたとき・同文・選択肢の逆順で見方が違う場合には、相手の回答だけが変化の理由だと決めつけません。当初の登録で用いた回答と補足は分けて表示します。

### 反論に使う出来高や短期線はいつの変化か

```powershell
python team_support_check.py --input $inputFile --folder $run --save
python team_reply_context.py --input $inputFile --folder $run --save
```

第4版の補足や月初の照合は同じ引数を両コマンドへ指定します。主張と弱点から反論候補にできる論点と、最初・全論点の回答で実際に選択した組を分けて数えます。

- 上昇日の平均出来高を下落・変わらずの日の平均と比べる期間は、当日を含む20営業日です。下落日の出来高が多くても、上昇日の商いの直接の裏付けにはなりません。直前の20営業日平均と当日の比較、当日を外した残り19営業日の比較はそれぞれ別の値です。比較できない場合には数値なしを維持します。
- 25日線の5日前比が上昇なら、計算期間を動かさず、当日の終値だけを調整後の前日終値としたときにもプラスかを点検します。前日の25日線や実際の終値は置き換えません。同じ日の値動きが複数の観測に及ぼす影響を見るための仮定です。実際の値動きに原因を帰したり、取引の成否を判定したりしません。

### 当日の変動を補って相互質問を比べる

第4版の相互質問と、同じ日の出来高・傾きの点検を保存した後の実測または補足で使います。

```powershell
python team_context_questions.py --input $inputFile --folder $run --limit 0 --inspect
# 補足対象があるときのみ実施
python team_context_questions.py --input $inputFile --folder $run --limit 12 --codex $cli
python team_context_questions.py --input $inputFile --folder $run --limit 0
```

相互質問の主張・指摘・反論候補に応じて、当日の騰落方向、出来高を当日抜きの19日で比較した方向、終値を前日の値に据え置いた場合の25日線の傾きの方向を追加します。金額、会社名や時刻は送りません。両条件とも同じ選択肢。独立に検討した段階で、同文と逆順を含む3回すべて一致する場合にのみ、補足前後で一致・変化を判定します。それ以外は揺れがある扱いです。問いが変わる場合があり、相手の回答を受け取った後の差にはその影響も含まれます。新たな判断を元の事前登録には採用しません。

### 当日の値動きを補った場合の質問と見方を確認する

第4版の `team_support_check.py --save`、`team_first_reply.py --save`、相互質問、`team_reply_context.py --save`、補足後の相互質問を上の手順で済ませます。`--context` は `--mutual` を含みます。初回登録が旧版のときは各コマンドで該当する第4版の入力と補足指定も使います。

```powershell
python team_daily_review.py --input $inputFile --folder $run --context --numbers --filings --risk-review --out "$folder/combined.html"
```

「当日の動きまで伝えるとどう変わるか」で、実際の終値や出来高と、匿名で両役に渡した説明を照合します。前日と同じ終値を置く例は一日だけ値を置き換えた仮定です。独立した初回の見方、問い、残る問題、次の確認について、補足前後それぞれの同文・逆順も含めて比較します。回答の一部が変化しても、精度や収益の改善を示すものではありません。

### 相互質問で挙がった確認先と実際の推移を読む

上記の `--mutual` または `--context` を指定して、日足の更新後に別名で画面を作ります。相手の回答を受けて両役が選んだ確認先を表示し、登録の価格と同じ会社・期間の資料から主張と弱点を点検します。第4版の検査は寄り付きまでに終わっていても事前登録の対象外です。

期間は1・5・20営業日。高値の突破が主張なら当初の直前60日高値、未突破が弱点なら各日の直前60日高値を使います。弱点の「反転」は比較がマイナスからプラスになったことを指します。たとえば上昇日と下落・変わらずの日の平均出来高の比は、資料の表示精度で1.00なら同水準、片方の資料がなければ比較不能です。値上がりと懸念の解消はそれぞれ確認します。決算の続報は `--filings` を併用して該当する業績の項目が確認できるかを調べます。

### 両役が同じ問いを選んだら、片方だけが分かった仮定で点検する

値動きを補う前と後の相互質問を再生できる状態で実行します。補足前の通常順初回に両役が同じ問いを選んだ会社が対象で、同文反復・選択肢を逆順にしたときや補足後の揺れも記録します。

```powershell
python team_question_limits.py --input $inputFile --folder $run --limit 0 --inspect
# 対象と利用枠を確認したときだけ。旧版の会社では元の再検査と同じ補足指定も渡す
python team_question_limits.py --input $inputFile --folder $run --limit 8 --codex $cli
python team_question_limits.py --input $inputFile --folder $run --limit 0
```

主張をもう一度裏付ける観測だけが届く場合、弱点が反転した観測だけが届く場合を別に質問します。仮定ごとに直接確認できたものと記載がないものを両方言い当てたかを検査。通常順と選択肢の逆順を比較し、自分の回答だけで再検討する場合と相手の回答も見る場合を区別します。見方や確認先には正解を置きません。相手の意見と新しい観測は区別します。

### 会社ごとに議論の要点だけを先に見る

保存済みの相互質問、当日の補足、問いが重複した場合の検査から作成します。該当のない試験について新しく依頼する必要はありません。資料は個人用の新しいHTMLに保存し、元の登録と実測時刻を維持します。

```powershell
python team_debate_view.py --input $inputFile --folder $run --out "$folder/debate.html"
```

初回と第4版が異なる場合は、元の再検査と同じ `--revised $revisedFile --supplement` を指定します。冒頭は当初の判断、会社ごとの問いと答えは別に実施した検査です。「仮定での結果」は片方の資料しかない場合の例です。「実際の値動き」には日足が届いた時点の比較だけを記します。5役の評価や資金、決算まで見るときは `team_daily_review.py` を併用します。

### 登録後の相互質問をまとめて点検・実行する

同じ実測1日の相互質問と補足に使う入口です。先に初回、対照、全論点の登録を済ませます。第4版を使い、古い登録日の第4版を検査する場合は元と同じ `--revised $revisedFile --supplement` を付けます。過去の月初の試行は対象外です。

```powershell
python team_debate_run.py --input $inputFile --folder $run --limit 0
# 今回追加してよい依頼数を明示するときだけ。下記は最大32回での例
python team_debate_run.py --input $inputFile --folder $run --limit 32 --codex $cli
python team_debate_run.py --input $inputFile --folder $run --limit 0
python team_debate_view.py --input $inputFile --folder $run --out "$folder/short-review.html"
```

上限0では登録の資料を読み取り、新規の依頼と保存はしません。`prepare` は当初の証拠や当日の材料の照合記録を準備する前、続く段階は相互質問、当日の補足、問いが重なった会社で片方の観測だけを確認する検査です。上限は順に12回、12回、8回。対象外の段階は依頼しません。会社数とモデルへの依頼数は異なります。

小さい上限でも一度の実行で指定した数まで進められます。上限で停止した場合は同じ入力・保存先を指定すると続きから進みます。開始済みで応答が不明なときは再送しません。使用枠の残量はこのコマンドでは判断できません。登録後の検査で初回の記録や優先を変更しません。定期実行は設定しません。

### 翌営業日の価格と、新たに入った候補の照合

候補日の試験フォルダーと登録はそのまま保持します。翌営業日の日足が届いた後は、当初の候補の価格点検と次の日の研究資料の作成を別々に行います。日足の点検は比較日の16時30分からで、当日の取得がまだなら未受信です。ここでの値動きは翌営業日の始値から終値までの比較で、仮に購入した損益を示すものではありません。

```powershell
python team_prices.py --date $tradeDate --save
python team_transition.py --input $inputFile --folder $run --peer-model gpt-6.3-astra
python team_claim_numbers.py --input $inputFile --folder $run
python team_forward_filings.py --input $inputFile --folder $run
```

同じ会社が別の記号になる日も、同じ記号を別の会社に使う日もあります。前日の銘柄を識別するのは登録した候補日と銘柄コードです。後から届いた決算は記録された受信時刻を確認して点検します。候補の入れ替わり、業績が変わったかどうか、株価が上がったかどうかは独立に記録します。

予定を照合するのは当日の発掘全社です。日足の資料作成に上限がある場合でも、対象外の会社を含めて当時の予定の件数と照合値を確認します。記号を付けて分析するのは選ばれた会社だけです。

### 翌朝の始値と当初の仮条件

`team_daily_review.py` と `team_debate_view.py` では、初日分の日足が届いた後、会社ごとに候補日終値から始値まで、始値から初日の終値までの変化を別々に表示します。成績確認の起点は従来どおり翌営業日の始値です。主張を見直す条件も、終値を使う当初の記録に従います。

仮条件を通った会社だけ、当初の仮の購入上限と損切り位置を使って始値を確認します。損切り位置以下で始まった場合、その位置で売れたとみなしません。上限を超えたときにも、日中の約定を推定しません。調整係数が1以外のときは、始値と比較する前日の終値だけを調整し、仮の価格との比較を保留します。

### 相手が見方を改める条件を答えたとき

相互質問と当日の動きを補った検査で、強気役か弱気役が見方を改める条件を直接尋ねた会社では、質問した役、答えた役、その役が回答した時刻と選択肢を表示します。「次の確認」は優先して調べたい対象なので、条件を尋ねた回答の代わりには使いません。日次の詳細と相互質問の要点、両方の「両役が次に確かめたかったこと」から読めます。

主張は候補日当時の見直し条件に最初に該当した日とその後の回復を確認します。指摘の改善は程度を指定していないので、弱点の比較が逆向きになった日だけを参考に表示します。両方を挙げた場合は別々に表示し、同日に起きたかを条件にしません。判断保留、未確認や資料不足も表示します。終値や出来高が変わったことは、決算の裏付けやAIが判断を変えた証拠にはなりません。事前登録や売買の判断には加えません。

### 全社で見方を改める条件を比較する

```powershell
python team_debate_run.py --input $inputFile --folder $run --conditions --limit 0
python team_debate_run.py --input $inputFile --folder $run --conditions --limit 32 --codex $cli
```

第4版の登録と追加検査の完了後、同じ入力と保存場所で確認します。2行目は実際に追加の検査を行う場合だけ使います。最初の相互質問と当日の値動きを加えた補足は同じです。最後の8回を、問いが重なった会社での検査か、主張と弱点が両方ある会社での検査のどちらかに使います。後者を選ぶ指定が `--conditions` です。最後の検査を開始した後は選んだ方法で再開し、同じ設定の試行を再利用します。

両役が、それぞれの会社について「主張だけが崩れて弱点は残る」「当初の主張は続き、弱点だけが逆方向になる」を個別に考え、どちらが判断を動かすかと理由を選びます。実際に片方だけが変化したと仮定して売買したり、価格を予測したりする検査ではありません。

独立した回答、選択肢を逆順にした回答、自分の初回だけでの再検討、自分と相手の初回での再検討を照合します。相手の意見がない時に「提示なし」を選んだか、ある時に相手が重く見た変化と決め手の両方が正しいかを点検します。自己再検討と相手を含む再検討の差を数え、順序と自己再検討で安定し相手の読み取りが正しい場合も別に数えます。回答の差が相手の意見の効果や、将来の利益につながるかは別の検証です。

### 二つの仮定と相手の回答を読み返す

上の `--conditions` で検査した場合も、表示は `team_debate_view.py` の同じコマンドを使います。短い記録の「相手の答えを読んで何が変わったか」に、両役が重み・決め手を読み取れた件数、並び順と自己再検討で変わった件数を表示します。重複した問いを選んだ会社数と、この検査をした会社数は異なることがあります。

各社の「二つの変化を別々に仮定」で、実際の観測とは分けて条件と両役の回答を比較できます。表には相手の初回も読んでから再検討した回答を載せます。詳細では独立・逆順・自分だけ・相手の初回も読んだ後の4段階を確認できます。最初の3段階で相手の意見が未提示だったことと、最後の段階で初回の見方と理由を区別できたかを表示します。

両役が初めから同じ変化と理由を選んだ場合は、自分の初回を繰り返しても一致します。初回の重みか理由が異なる場合を別集計し、その中で未提示の3回と相手を読んだ後の両方を区別できた件数を示します。どちらも一致した会社しかない場合は未判定です。

### 増減率が保留でも、金額で確認できる実績と修正予想

`team_window_review.py` では、業績の比較欄の「金額の補足」から売上高と営業損益を別々に確認できます。同じ期間かつ同じ連結区分・基準で公表された実績が対象です。前年が赤字やゼロで増減率を計算しなかった場合も、赤字幅の変化、黒字や赤字への転換を別に確認します。金額を確認できない項目はゼロとしません。

同一年度の通期会社予想について、決算短信と業績予想修正のどちらであっても、前回と今回の営業利益予想を確認できた場合は、同じ二資料で最終損益の予想も別に比較します。直前の発表に記載がない場合、より古い資料で補いません。前回と今回がどの種類の資料かは、公表日と併せて表示します。比較しているのは同じ年度の公表額です。別途の修正発表の有無や修正の理由、実績での達成はここからは分かりません。初回の判断材料は変わりません。

受信記録に、前年同期を含む同じ事業年度の別の累計期間で、異なる公表額がある場合は「原文の確認が必要」と表示します。数字が違った時期の末日も併記します。その差額を比較対象の訂正額に使いません。ここに警告がなくても訂正の有無は確定しません。前年と当期の公表日を確認し、会社の最新資料の前年同期欄と照合してください。

### 同じ決算で、実績と修正予想の取り違えを確認する

```powershell
python team_debate_run.py --input $inputFile --folder $run --conditions --financial-context --limit 0
python team_debate_run.py --input $inputFile --folder $run --conditions --financial-context --limit 32 --codex $cli
```

2行目は新規の検査を行うときだけ使います。初回の優先、通常の相互質問、当日の日足を補足した相互質問はそのままです。最後の8回の開始時に選び、再開時にも同じ指定を使います。途中から決算を追加したり除いたりはできません。確認画面の作成時は保存した設定を使います。

追加するのは当時の受信資料から匿名化した決算の補足です。金額、名称、開示番号、日付は渡しません。実際の営業損益の黒字・赤字、通期の営業と最終の修正方向、別の期間の再公表額に差があるとの注意の有無を両役に答えてもらいます。自分と相手の初回の決算欄は伏せて、再検討でも同じ事実を確認します。決算4欄は仮定した変化と切り分けてください。

「実績と予想を区別できたか」に、4欄すべて一致した回答数、両役が4段階で全問一致した会社数を表示します。補足が空の会社は集計外です。会社ごとの補足と読み取り結果で、間違えた欄も確認できます。補足の読み取りは、仮定についての意見の一致、会社の情報の正しさ、運用成績とは別の指標です。
