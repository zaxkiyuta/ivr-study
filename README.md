# IVR-Study
学習アプリ2026

## 医療用マニュアル自動生成 (generate_manual.py)

`videos` フォルダ内の動画群を解析し、CTガイド下 腎凍結療法の標準作業マニュアル
(`manual.md`)を自動生成するスクリプトです。

- **動画解析**: Google Gemini (`gemini-2.5-flash`) が各動画を時系列に要約
- **マニュアル統合**: Anthropic Claude (`claude-3-7-sonnet-latest`) が全要約を統合・構造化

### セットアップ

```bash
# 1. 依存ライブラリのインストール
pip install -r requirements.txt

# 2. API キーの設定(.env を作成)
cp .env.example .env
# .env を編集し GEMINI_API_KEY / ANTHROPIC_API_KEY を設定
```

環境変数を直接エクスポートしても動作します:

```bash
export GEMINI_API_KEY="..."
export ANTHROPIC_API_KEY="..."
```

### 使い方

```bash
# 解析したい動画(.mp4, .mov 等)を videos/ に配置してから実行
python generate_manual.py
```

### 生成物

| ファイル | 内容 |
| --- | --- |
| `extracted_texts.json` | 各動画の要約テキスト(中間結果) |
| `manual.md` | 統合された最終マニュアル |

### 補足

- 対応拡張子: `.mp4`, `.mov`, `.avi`, `.mkv`, `.webm`, `.m4v`, `.mpg`, `.mpeg`
- 進捗(例: `動画 1/40 を解析中...`)がターミナルに表示されます。
- `claude-3-7-sonnet-latest` は要件で指定されたモデルです。Claude Sonnet 3.7 は
  提供終了予定/済みのため、動作しない場合は `generate_manual.py` の `CLAUDE_MODEL`
  を現行モデル(例: `claude-sonnet-5`)へ変更してください。
