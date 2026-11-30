# 日本株AI投資チーム

専門AIが同じ候補を分析し、強気側と弱気側が互いの根拠を検討する。統括AIが議論を踏まえて候補を比較し、本人が投資の可否を判断する。

## 開発環境と役割

| 場所 | 役割 |
| --- | --- |
| Codex Cloud | AIチームの実装、データ処理、バックテストの開発 |
| GitHub | コードと実装仕様の版管理。クラウドとPCから同じ版を参照 |
| Windows PC | Excelと楽天証券マーケットスピード II RSSの接続・実機確認。初回の試作もここで検証 |
| Notion | 設計と合意の正本 |

[Notionの設計ハブ](https://app.notion.com/p/42870629f1ed81b298f4f4b4207e475f)

## 今回の試作

Python 3.10以降と標準ライブラリで動く。入力は比較したい候補と、判断時刻までに利用可能だった資料のJSON。5つの専門AIの出力、強気側の主張、弱気側の反論、強気側の再応答、統括AIの比較と不確実性をJSONで返す。

```sh
python investment_team.py sample_input.json --demo
python -m unittest -v
```

デモは架空データと定型応答を使う。実行経路とデータの受け渡しを手元で確認できる。

### 実APIで試す場合

OpenAI APIキーを環境変数 `OPENAI_API_KEY` に設定し、構造化出力をサポートするモデルを指定する。APIには入力資料が送られるので、外部送信できる資料を指定する。候補が1件なら9回、2件なら14回のAPI呼び出しが発生する。

```sh
python investment_team.py sample_input.json --model YOUR_MODEL
```

[OpenAI APIの構造化出力](https://developers.openai.com/api/docs/guides/structured-outputs)

## 設計全体との対応

- **今回実装**　候補入力 → 5専門役の個別分析 → 賛否の議論と再応答 → 統括役の比較。資料IDを成果に残し、未知の資料IDと入力にない銘柄コードを拒否する。
- **次の段階**　4つの入口からの候補抽出、実データ取得、確定した資金・売買ルールの照合、バックテスト。売買条件の数値、議論の上限、使用モデルは設計レビューと検証を経て決める。
- **将来**　Windows側のExcel／楽天RSS連携。運用条件と承認方法を確定してから進める。

`local-data/` と `output/` はローカル作業用。GitHubへの初回接続時も、鍵や契約データは作業ツリーの公開対象に含めない。
