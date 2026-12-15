# 追加料金なしで日足を取り込む

目的はPCからデータを送らず、当日のRSS出力と過去の日足から候補資料を作ること。入力は下記CSV、出力は端末内の研究用JSON。古い日付、休場、欠損、重複、未確定、再取得待ちでは新しい候補を出さない。架空CSVでこの動作を確認した後、実機では3銘柄、次に1306を含む一日分で単位・所要時間・件数を照合する。実機試験は別に記録する。

## 取得元と役割

- 当日の株価は[楽天RSS](https://marketspeed.jp/ms2_rss/onlinehelp/ohm_001/ohm_001_08.html)。Windows版ExcelとマーケットスピードIIへのログインが必要。注文機能は使わない。[市況情報の同時表示上限](https://marketspeed.jp/ms2_rss/onlinehelp/ohm_002/ohm_002_08.html)は合計500銘柄。200件ずつの分割取得は実機確認待ち。
- 過去検証は[J-Quants Free](https://jpx-jquants.com/ja/spec/data-spec)。株価は直近12週を含まないため、当日の不足分を埋めない。有料プランには移行しない。
- [東証日報](https://www.jpx.co.jp/markets/statistics-equities/daily/01.html)は一部銘柄の手動照合候補。[利用条件](https://www.jpx.co.jp/term-of-use/index.html)を考慮し、自動転用や再配信の前提にしない。
- 外部保存・AI入力の利用範囲は未確認。新規設定ではローカル保存のみ。旧ブックでは必ず「GitHubに送る」を「いいえ」に変更する。生データ、鍵、個人情報をソース管理に含めない。

## 毎日の確認

[Windowsの準備](RSS_SETUP_GUIDE.md)を済ませ、引け後に DailyRun を使う。マクロはRSSの現在日付と当日が一致する行を確認し、比較用ETFの1306を別途加える。日付の合う有効行が9割未満なら当日ファイルの保存を止める。9割は通信不良検出用の仮条件。2026年12月15日の引け後、Windows版Excelで東証3銘柄の各9項目を取得し、日付の一致と「出来高×出来高加重平均÷売買代金」がいずれも約1000になることを確認した。RssMarketの売買代金をそのまま出力する場合は千円単位として扱う。1306を含む一括取得とCSV出力は未検証。

```sh
python -m swing.local_day --demo
python -m swing.local_day --root C:/autovest-data --value-scale 1000
```

架空CSVで千円入力が一度だけ円換算され、単位の誤指定で停止することを確認する。既に円換算したCSVに限り `--value-scale 1` を使う。日本時間の当日を点検し、取得元の日付・価格範囲・出来高・単位と売買代金の整合・履歴・重複を検査する。正常なら research/YYYY-MM-DD.json に対象数・候補・分析用資料を保存する。失敗時は終了コードを非ゼロにする。再実行で既存の異なる結果を上書きしない。過去の日付は戦略比較側で扱う。外部AIや実口座を呼び出さない。

## CSVの形式

- daily/YYYY-MM-DD.csv は date,code,open,high,low,close,volume,value,prev_close,source_date の順。取得元日付がない旧データは当日用に使えない。
- backfill/ 以下は date,code,open,high,low,close,volume。過去の売買代金は終値×出来高で近似する。
- meta/codes.csv は code,name,market。従来どおり国内株の銘柄マスターを使い、1306は読み込み時に追加する。
- 文字コードはUTF-8。分割や前日終値の不一致、調整済み価格の扱いは実機で確認する。日付照合だけでは場中の更新停止や取引所の全休場日を判別できない。完全無人運転は未検証。

## CSV到着待ちと日次記録

目的はCSV出力後の手作業を減らし、取得失敗と候補ゼロを区別すること。入力は当日のCSV、確認済みの単位、待機上限。完了条件はファイルが遅れて到着しても資料が一度だけ保存され、未着・不正時には資料を作らず、日付ごとに理由と状態が残ること。

```sh
python -m swing.local_day --root C:/autovest-data --value-scale 1000 --wait-minutes 30
```

上記は売買代金が千円で、最大30分待つ例。平日引け後に起動し、当日ファイルの到着を自動で待つ。翌日には繰り越さない。Excelのログイン、マクロ起動、定期実行の登録は含まない。取得の進捗は status/YYYY-MM-DD.json に端末内で記録する。判定は必ず当日付の状態から読む。過去の結果ファイルがあっても保留時には使用しない。

| 状態 | 意味 |
| --- | --- |
| waiting / checking | 取得待ちまたは点検中。異常終了した場合も正常完了扱いにしない |
| missing / blocked | 当日分の未着またはデータ不備。終了コードは非ゼロ |
| no_candidates / ready | 正常に完了し、候補ゼロまたは候補あり |
