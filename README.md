# AUTOVEST（オートベスト）｜日本株AI投資チーム

システムの名前は **AUTOVEST**（オートベスト、Auto＋Invest。2026年12月1日 本人決定）。リポジトリ名は ai-investment-team のまま。

日次の模擬運用はプログラムで価格・業績・開示を整理し、分析、反証、統括の3役で原則5営業日の仮説を審査します。AIなし、分析だけ、3役の口座を同じ日足と売買条件で比較します。実資金の最終判断は本人が行います。

## 今の段階

営業日21時ごろにダッシュボードの「10万円枠の確認」で[楽天のリンク注文に使う条件](docs/PAPER_CHECK.md#夜の楽天リンク注文の確認)を照合します。楽天での条件登録は本人が行う方針です。日足と3役の確定記録から手数料・余力の照合対象を最大1社表示します。別の手入力台帳で注文状態を記録できます。実口座の認証・資金移動・発注は行いません。

[日次の模擬記録](docs/PAPER_CHECK.md)を開始しました。本人用の [ダッシュボード](docs/PAPER_CHECK.md#本人用ダッシュボード) は `%LOCALAPPDATA%\Autovest\paper-light\dashboard.html` です。「成績比較」で[419営業日の過去検証](docs/PAPER_CHECK.md#毎営業日の復元)、日次の模擬記録、旧月初試算を分けて確認できます。「決算日比較」では発表予定が不明な会社を条件付きで含めた場合の対象と損益を別枠で追います。「選出・除外の理由」から一次候補全社の決算予定、条件判定と採点を確認できます。審査は通過した上位5社まで。画面では模擬資産と日別の取引、銘柄別の議論、依頼回数、Codexの利用枠と追加クレジットを確認できます。簡易版は同じ場所の `latest.html` です。通常の候補作成が停止中でも、照合済みの研究対象を別に記録します。実口座への発注はありません。

研究中です。Windowsで実在の候補を使い、ChatGPTにサインインした公式Codex CLIで仮説を点検しています。一般ニュースの網羅、利益の改善、無人の売買は確認していません。発注機能はこの試験の対象外です。

- [本人用の見方と実行手順](docs/TEAM_RESEARCH.md)から始めます。日次の取得結果と、翌営業日の寄り付き前に登録する研究資料は別です。第4版は `team_preopen_status.py` で確認、`team_preopen_run.py` で実行、`team_daily_review.py` で再生します。
- [候補発掘と判断の責務](docs/ARCHITECTURE.md)に、3役の分担、機械判定で何が決まり、本人がどの記録を確認するかをまとめています。
- [20営業日の研究と夜間起動の点検](docs/PAPER_CHECK.md#夜間起動と追加研究をまとめて点検する)は、元の計画と決算見送りの追加計画を両方固定した場合に使います。採点前は記録状況のみ、両方の採点を再現できたら判断週の内訳とAI費控除後の差額も確認できます。連続した2期間以上は[日本語の要約](docs/PAPER_CHECK.md#連続した期間の要点を日本語で確認する)で確認できます。
- [開発計画](docs/ROADMAP.md)の「現在地」と「次のPR」で実測の登録と事後検証を区別します。通常のテストは `python -m unittest -v` でオフライン実行できます。`python -B paper_series_rehearsal.py` は[架空の40営業日](docs/PAPER_CHECK.md#架空の40営業日で夜間の復旧から週別検算まで試す)で夜間の障害と復旧、週ごとの見送りと3役の効果の集計を試せます。

### 比較試験と以前の版

[AIチームの架空2社の試験](docs/TRIAL_AI_CALLS.md)では、専門担当と議論、逆張りの研究、資金確認、リスク、統括を段階別に試す。保存済みの結果から `python team_report.py --folder <試験フォルダ> --out <新しいHTMLファイル>` で確認画面を作る。日次の実在候補とは区別する。

[実在の会社で議論を検証する手順](docs/TEAM_RESEARCH.md) は、何を確認するか、試験の上限、登録、再生、1・5・20営業日の比較をまとめたもの。手動の `team_research_run.py` で初回の議論と追加の検査を同じ入力から実行できる。

[ChatGPTの契約枠での比較試験](docs/TRIAL_AI_CALLS.md)では、`python team_examples.py --demo` で架空の対照例を点検する。実在候補は `team_inputs.py` で端末に固定し、`team_session.py` からモデルに匿名の比較方向と定型の確認結果だけを渡す。新規上限を明示し、保存版は上限0で再現する。試験は日次取得から独立しており発注しない。

実在の研究候補で比較が終わったら、`python team_dashboard.py --input <固定資料> --folder <試験の出力先> --repeat --out <端末内の新しいHTMLファイル>` で、単独とチームの違い、根拠、未解決点、優先の扱いを読み直せる。弱気の再試行が未実施なら `--repeat` を省く。注記の対照と論点別の追加検討まで終わっていれば `--extended` を付ける。外部通信・モデルの呼び出しは行わない。

日次レポートは端末内の `%LOCALAPPDATA%\Autovest\jquants-light\latest.html` を開く。実在の研究候補で5担当の準備状況を確認するには `python light_team_check.py --out <端末内の新しいHTMLファイル>` を使用する。AIは呼び出さない。詳細は[取得状況と比較研究](docs/DATA_PULL.md)を参照。

初回は `python light_setup.py` で[課金前の点検](docs/DATA_PULL.md)を実行する。契約・キー・ネット接続は不要。利用開始後の接続確認は別操作。

[開発計画](docs/ROADMAP.md)に沿って、利益と本人の手間を両方測る。研究用の模擬運用を実施中。[J-Quants Lightでの日次準備](docs/DATA_PULL.md)は `python light_day.py --demo`、定期取得の状態は `python light_roster.py` で確認する。通常の条件と、照合済みの銘柄だけを使う比較研究、登録済みの楽天RSS試験を区別する。AIは既存のChatGPT Proの利用枠に限定する。実配信の基準日の照合は確認済み。利益の検証は未完了。

## 戦略の比較

[複数の模擬口座で比較](docs/STRATEGY_COMPARE.md)する。 `python -m swing.compare --demo` は架空データで動き、APIを使わない。

## バックテスト（プログラム部分）

AIを呼ばずに、一次絞り込み・損切りとトレイル幅・株数の計算・ルールだけの売買を過去データで試す。Python 3.10以降、標準ライブラリのみ。

```sh
python run_backtest.py --demo        # 架空のデータで動作確認
python -m unittest -v               # テスト
# J-Quants無料版のAPIキーを、クラウド環境のネットワークのシークレット（api.jquants.com、x-api-key）か環境変数 JQUANTS_API_KEY に入れてから
python run_backtest.py --from 2024-09-01 --to 2026-09-01
```

取り込んだデータは local-data/ に保存し、GitHubには入れない（J-Quantsの規約は個人の私的利用のみ）。計画は project-files の design/backtest-plan-and-step3.md。

## 読む順番

1. [現在の研究](docs/ARCHITECTURE.md)と[全体フロー](docs/FLOW.md)。以前の構想と現在の実測で使う役割を確認
2. [引き継ぎ書](docs/CLAUDE_HANDOFF.md)にある決定・暫定・未決の区分と、[決定ログ](https://app.notion.com/p/42870629f1ed81c6b4dafe21918c7f66)での本人の合意を確認
3. [開発計画](docs/ROADMAP.md)で現在地と次のPRを確認
4. [AGENTS.md](AGENTS.md)で開発担当の作業ルールを確認

## 役割

| 場所 | 役割 |
| --- | --- |
| 開発担当AI | 開発担当。設計資料の整理、実装、テスト、過去データでの検証 |
| GitHub | 設計資料とコードの版管理 |
| Windows PC | J-Quants Lightの日次取得と研究資料の確認。楽天RSSの実機照合は別の試験 |
| Notion | 本人が合意した投資方針の決定ログ |

[Notionの設計ハブ](https://app.notion.com/p/42870629f1ed81b298f4f4b4207e475f)

`local-data/` と `output/` はローカル作業用。鍵や契約データはリポジトリに入れない。
