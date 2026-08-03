# IVR-Study
学習アプリ2026

## 医療用マニュアル自動生成 (`generate_manual.py`)

動画群から Google Gemini と Anthropic Claude を用いて、
『CTガイド下 腎凍結療法（Cryoablation）標準作業マニュアル』を
Markdown 形式で自動生成するスクリプトです。

### 処理フロー
1. `videos/` フォルダ内の全動画（`.mp4`, `.mov` 等）を収集
2. 各動画を Gemini (`gemini-2.5-flash`) に送信して操作手順を時系列で要約
3. 要約結果を `extracted_texts.json` に保存
4. 全要約を Claude (`claude-3-7-sonnet-latest`) に渡してマニュアルを統合・構造化
5. 結果を `manual.md` に書き出し

### セットアップ
```bash
# 依存ライブラリのインストール
pip install -r requirements.txt

# API キーの設定（.env.example をコピーして編集）
cp .env.example .env
# .env を開いて GEMINI_API_KEY と ANTHROPIC_API_KEY を記入
```

環境変数を直接エクスポートしても構いません:
```bash
export GEMINI_API_KEY="..."
export ANTHROPIC_API_KEY="..."
```

### 実行
```bash
# 解析したい動画を videos/ フォルダに配置してから実行
python generate_manual.py
```

進捗（例: `動画 1/40 を解析中...`）がターミナルに表示され、
完了すると `manual.md` が生成されます。
