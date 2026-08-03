# 医療用マニュアル自動生成スクリプト

動画群（CTガイド下 腎凍結療法の操作手順）から、Markdown形式の標準作業マニュアルを
自動生成するスクリプトです。

- **動画解析**: Google Gemini (`gemini-2.5-flash`) が各動画を時系列で要約
- **統合・構造化**: Anthropic Claude が全要約を1つのマニュアルに統合

## セットアップ

### 1. 依存ライブラリのインストール

```bash
pip install -r requirements.txt
```

### 2. APIキーの設定

`.env.example` をコピーして `.env` を作成し、キーを設定します。

```bash
cp .env.example .env
# .env を編集して GEMINI_API_KEY と ANTHROPIC_API_KEY を設定
```

環境変数として直接エクスポートしても構いません。

```bash
export GEMINI_API_KEY="..."
export ANTHROPIC_API_KEY="..."
```

### 3. 動画の配置

`videos/` フォルダに解析したい動画ファイル（`.mp4`, `.mov` など）を配置します。

## 実行

```bash
python manual_generator.py
```

処理中は以下のように進捗が表示されます。

```
40 件の動画を検出しました。

動画 1/40 を解析中... (step01.mp4)
  -> 完了 (523 文字)
動画 2/40 を解析中... (step02.mp4)
  -> 完了 (612 文字)
...
Claude によるマニュアル統合を実行中...

完了しました。マニュアルを書き出しました: manual.md
```

## 出力ファイル

| ファイル | 内容 |
|---|---|
| `extracted_texts.json` | 各動画の要約テキスト（中間成果物） |
| `manual.md` | 最終的な統合マニュアル |

## モデルについての注意

要件で指定された `claude-3-7-sonnet-latest` は **2026-02-19 に提供終了** しています。
そのままではリクエストが 404 になる可能性があるため、環境変数で差し替えできるように
しています。現行モデルを使う場合は以下のように指定してください（`claude-sonnet-5` 推奨）。

```bash
export CLAUDE_MODEL="claude-sonnet-5"
```
