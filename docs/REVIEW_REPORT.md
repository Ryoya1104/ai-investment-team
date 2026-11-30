# 候補とAI判断を一つのレポートで読む

保存した実行結果から、モデルを再実行せずにMarkdownレポートを生成する。

```sh
python render_review.py output/review.json output/review.md
```

レポートには、実行方法、統括AIの提案、候補に入った入口、5担当それぞれの見立てと不足情報、賛否の議論、機械判定、リスク担当の確認を掲載する。チャートの3担当は同じ分野の分析として表示する。

## 新規チェックアウトで試す

```sh
python investment_team.py sample_input.json --demo > demo.json
python render_review.py demo.json demo.md
```

Windows PowerShell 5.1では最初の出力を `| Set-Content -Encoding UTF8 demo.json` に替える。実モデルの保存済みJSONにも同じ生成処理を使う。注文額・決算・想定損失やリスク担当が元の実行で動かなかった場合、レポートは記録なしと表示する。

## 今回作った実例

[任天堂・トヨタ・NTTの保存済み分析を読める形にした例](examples/REVIEW_REPORT.md)。この例は、以前Windowsで実モデルを実行したJSONから生成した。10件の専門分析を再利用した実行の記録で、銘柄の入力は当時の手動選定。今回、新しいモデル呼び出しは行っていない。最新の4入口による候補選定結果とは実行条件が異なる。

最新の4入口との受け渡し、各担当の出力、未実行項目の表示は、定型応答のテストで確認した。[4入口の入力と再現手順](FOUR_ROUTES_REPLAY.md)
