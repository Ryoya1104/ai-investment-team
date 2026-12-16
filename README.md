# AUTOVEST（オートベスト）｜日本株AI投資チーム

システムの名前は **AUTOVEST**（オートベスト、Auto＋Invest。2026年12月1日 本人決定）。リポジトリ名は ai-investment-team のまま。

毎日、東証全体から数週間のスイングトレード向けの銘柄を探し、4つの専門AI（トレンド、ブレイクアウト、ファンダメンタル、ニュース）が独立に評価し、統括AIが0〜5銘柄程度を出口戦略つきで提案する。買うかどうかは本人が決める。

## 今の段階

[AIチームの架空2社の試験](docs/TRIAL_AI_CALLS.md)では、専門担当と議論、逆張りの研究、資金確認、リスク、統括を段階別に試す。保存済みの結果から `python team_report.py --folder <試験フォルダ> --out <新しいHTMLファイル>` で確認画面を作る。日次の実在候補とは区別する。

[実在の会社で議論を検証する手順](docs/TEAM_RESEARCH.md) は、何を確認するか、試験の上限、登録、再生、1・5・20営業日の比較をまとめたもの。手動の `team_research_run.py` で初回の議論と追加の検査を同じ入力から実行できる。

[ChatGPTの契約枠での比較試験](docs/TRIAL_AI_CALLS.md)では、`python team_examples.py --demo` で架空の対照例を点検する。実在候補は `team_inputs.py` で端末に固定し、`team_session.py` からモデルに匿名の比較方向と定型の確認結果だけを渡す。新規上限を明示し、保存版は上限0で再現する。試験は日次取得から独立しており発注しない。

実在の研究候補で比較が終わったら、`python team_dashboard.py --input <固定資料> --folder <試験の出力先> --repeat --out <端末内の新しいHTMLファイル>` で、単独とチームの違い、根拠、未解決点、優先の扱いを読み直せる。弱気の再試行が未実施なら `--repeat` を省く。注記の対照と論点別の追加検討まで終わっていれば `--extended` を付ける。外部通信・モデルの呼び出しは行わない。

日次レポートは端末内の `%LOCALAPPDATA%\Autovest\jquants-light\latest.html` を開く。実在の研究候補で5担当の準備状況を確認するには `python light_team_check.py --out <端末内の新しいHTMLファイル>` を使用する。AIは呼び出さない。詳細は[取得状況と比較研究](docs/DATA_PULL.md)を参照。

初回は `python light_setup.py` で[課金前の点検](docs/DATA_PULL.md)を実行する。契約・キー・ネット接続は不要。利用開始後の接続確認は別操作。

[開発計画](docs/ROADMAP.md)に沿って、利益と本人の手間を両方測る。現時点では研究・模擬運用の準備段階。[J-Quants Lightでの日次準備](docs/DATA_PULL.md)は `python light_day.py --demo`、定期取得の状態は `python light_roster.py` で確認する。通常の条件と、照合済みの銘柄だけを使う比較研究、登録済みの楽天RSS試験を区別する。AIは既存のChatGPT Proの利用枠に限定する。実配信の基準日の照合は確認済み。利益の検証は未完了。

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

1. [全体フロー](docs/FLOW.md)：0〜9の段階、それぞれ誰が何をするか、銘柄がどこで減るか
2. [引き継ぎ書](docs/CLAUDE_HANDOFF.md)：決定・暫定・未決の区分、投資スタイル、お金のルール、要件、未決の一覧、用語の説明
3. [開発計画](docs/ROADMAP.md)：現在地と次にやること
4. [AGENTS.md](AGENTS.md)：開発担当の作業ルール

## 役割

| 場所 | 役割 |
| --- | --- |
| 開発担当AI | 開発担当。設計資料の整理、実装、テスト、過去データでの検証 |
| GitHub | 設計資料とコードの版管理 |
| Windows PC | 楽天証券マーケットスピードII RSSで、平日15時30分以降に株価データを取る（数分） |
| Notion | 本人が合意した投資方針の決定ログ |

[Notionの設計ハブ](https://app.notion.com/p/42870629f1ed81b298f4f4b4207e475f)

`local-data/` と `output/` はローカル作業用。鍵や契約データはリポジトリに入れない。
