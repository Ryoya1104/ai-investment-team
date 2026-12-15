# 1日分の流れの予行演習（定期タスクの手順書）

## ニュース担当の個別試験

目的は、当時の企業発表に限ってニュース担当に渡し、訂正・撤回前の説明が推薦に混ざるのを防ぐこと。入力は銘柄、判断時刻、対象期間の始点、発表ごとの公開時刻と入手時刻、版、出典、事実と懸念。出力は担当用の指示文と資料、回答を与えた場合は引用の検査結果。完了条件は、判断時刻を過ぎた情報と取り消された内容を渡さず、同じ開示を重複して数えず、根拠のない推薦を統括に渡さないこと。

試験用の入口は `python news_analyst.py --demo`。実際の情報を用意する場合は `python news_analyst.py --input news.json --out local-data/news`。外部モデルを呼ばない。日次の予行演習とは独立して、既存の DayPlan にも追加できる。登録済みの60営業日試験の計算コードを固定するため、試験用の処理は swing の外に置く。

JSONには5桁の code、since、as_of、events を入れる。時刻はすべて時差つきのISO形式。両端を含む公表期間で選び、判断時点までに入手した版だけを使う。events の各行には code、発表を通じて同じ event_id、1から連番の revision、published、received、出典のHTTPS URLである source、状態 status が必要。active の版は headline、fact、risk を持ち、withdrawn は撤回を示す。元資料の正しさと同一発表の識別は入力作成時に確認する。

`--answer 回答.json` を加えると準備時と別のフォルダに検査済みの結果を保存する。回答は共通の専門AIの形式で、推薦・非推薦は同一資料の公表時刻、事実と反対材料を引用する。統合時は価格担当の回答を反映した後で `news_analyst.attach` を使い、検査済みの回答を統括の資料に渡す。既存の上限で対象外となった銘柄を復活させない。指示文には社名やコード、URLを自動挿入しない。開示本文の匿名化は別途必要。

## 株価を使った予行演習

平日に1回、定期タスクがこの手順で1日分の流れを最後まで通す。**模擬運用ではなく予行演習**：
J-Quants無料版（約12週間遅れ）で使える最新の営業日を「今日」とみなす。実際の注文や外部への送信はしない。

- 目的：一次絞り込み → 専門AI（トレンド・ブレイクアウト）→ 統括AI → 注文票 → 記録 が毎日止まらずに通ること、
  1日に使うAIの量（トークン）が Claude Pro の枠に収まるかを測ること。
- 完了条件：`report.md` と `record/<日付>.json` ができ、usage.csv に呼び出しごとの量が残っていること。
- 本人の了承：お金のかからない自動の仕組み（定期タスクを含む）は、本人に聞かずに作って動かしてよい（2026年12月6日）。
- まだ入っていないもの：ファンダメンタルAI・ニュースAI（資料がない）、段階4の議論、持っている銘柄の管理。
  数値（1日に見る銘柄の上限5、損切り＝10日安値の0.5%下、トレイル幅など）はすべて研究用の仮の値。

## 手順

1. リポジトリの最新の main で動かす。J-Quantsのキーがある環境（ai-investment-team）で動かす。
2. 取り込み：`python rehearse_day.py prepare --out output/rehearsal`
   無料版は1分に5回までなので、150営業日分で約30分かかる。**バックグラウンドで動かし、終わりの知らせを待つ**（待つ間に何度も確かめない）。
   取り込んだデータは local-data/（GitHubに入れない）に置く。1日分で約1MBあるので、project-files には置かない。
   出力の最後の行に日付と指示文の数が出る。指示文が0件なら手順5へ。
3. `output/rehearsal/<日付>/prompt_XXX.txt` ごとに、**新しい部下のAIを1つずつ**作る。種類は `swing-analyst`、モデルは軽いもの（haiku）。頼む文：
   > ファイル <prompt のパス> を読み、そこに書かれた担当として、指示どおりに答えてください。ほかのファイルやコードは見ないでください。答えのJSONだけを、Write で <answer のパス> に書いてください。

   answer のパスは prompt と同じ番号の `answer_XXX.txt`。終わったときの知らせにある使った量（total_tokens）と時間（duration_ms）を
   `usage.csv`（見出し `k,tokens,ms`、k は番号 000 など）に1行ずつ書く。
   `swing-analyst` が見つからないときは `general-purpose` に軽いモデルを指定し、report.md の最後にそう書き足す。
4. `python rehearse_day.py lead --out output/rehearsal/<日付>`。`lead_prompt.txt` ができたら、手順3と同じ頼み方で
   `lead_answer.txt` に答えさせ、usage.csv に k を `lead` として書く。できなければ（推薦なし）飛ばす。
5. `python rehearse_day.py finish --out output/rehearsal/<日付>`。report.md・record/・lead_result.json ができる。
6. 結果を残す：`output/rehearsal/<日付>/` から state.pkl を除いた中身を `/mnt/project-files/rehearsal/<日付>/` に写す。
   写せないときは、ブランチ `claude/rehearsal-<日付>` に `rehearsal/<日付>/` として commit して push する
   （J-Quantsの生データは入れない。report.md・record・prompt・answer・usage.csv だけ）。
7. 同じ日付の結果がもうあれば、やり直さずに終える（無料版の日付は数日に1回しか進まないことがある）。
8. 始めた時刻・終えた時刻（日本時間）、呼び出しの数と合計の量、失敗を report.md の最後に書き足す。
9. 本人への知らせ：`brief.md`（結論と注文票だけ、10行以内）の中身を、そのままこの実行の最後の返事として本人に送る。詳しい中身は写した report.md を指す。失敗した日は、何が止まったかを1〜2行で送る。

## 気をつけること

- 注文、外部への送信、有料のAPIは使わない。モデル名はリポジトリに書かない。
- 1時間に100回までの上限があるので、部下のAIは一度に10件まで、順に呼ぶ。
