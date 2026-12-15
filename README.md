# AUTOVEST（オートベスト）｜日本株AI投資チーム

システムの名前は **AUTOVEST**（オートベスト、Auto＋Invest。2026年12月1日 本人決定）。リポジトリ名は ai-investment-team のまま。

毎日、東証全体から数週間のスイングトレード向けの銘柄を探し、4つの専門AI（トレンド、ブレイクアウト、ファンダメンタル、ニュース）が独立に評価し、統括AIが0〜5銘柄程度を出口戦略つきで提案する。買うかどうかは本人が決める。

## 今の段階

**設計と要件を固めている段階**（2026年12月1日〜）。リポジトリには設計資料と、プログラム部分のバックテスト（AIは呼ばない）がある。移行前の構成で作った試作プログラムは2026年12月1日に削除した（GitHubの履歴のコミット 732eb6f から読める）。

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
4. [AGENTS.md](AGENTS.md)：開発担当（Claude）の作業ルール

## 役割

| 場所 | 役割 |
| --- | --- |
| Claude Code | 開発担当。設計資料の整理、実装、テスト、過去データでの検証 |
| GitHub | 設計資料とコードの版管理 |
| Windows PC | 楽天証券マーケットスピードII RSSで、平日15時30分以降に株価データを取る（数分） |
| Notion | 本人が合意した投資方針の決定ログ |

[Notionの設計ハブ](https://app.notion.com/p/42870629f1ed81b298f4f4b4207e475f)

`local-data/` と `output/` はローカル作業用。鍵や契約データはリポジトリに入れない。
