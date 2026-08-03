"""
CTガイド下 腎凍結療法 操作手順マニュアル自動生成スクリプト

処理の流れ:
  1. videos/ フォルダ内の動画ファイルを検索
  2. 各動画を Google Gemini (gemini-2.5-flash) に送信し、操作手順を時系列で要約
  3. 全要約を Anthropic Claude に渡し、標準作業マニュアル (Markdown) に統合
  4. 結果を manual.md に書き出し

必要な環境変数 (.env または環境変数):
  GEMINI_API_KEY     : Google Gemini API キー
  ANTHROPIC_API_KEY  : Anthropic Claude API キー
"""

from __future__ import annotations

import os
import sys
import time
import json
from pathlib import Path

from dotenv import load_dotenv
from google import genai
import anthropic


# ---------------------------------------------------------------------------
# 設定
# ---------------------------------------------------------------------------

# 動画を格納したフォルダ
VIDEOS_DIR = Path(__file__).parent / "videos"

# 抽出テキストの一時保存先
EXTRACTED_JSON = Path(__file__).parent / "extracted_texts.json"

# 最終出力ファイル
OUTPUT_MANUAL = Path(__file__).parent / "manual.md"

# 対象とする動画拡張子
VIDEO_EXTENSIONS = {".mp4", ".mov", ".avi", ".mkv", ".webm", ".m4v", ".mpeg", ".mpg"}

# 使用モデル
GEMINI_MODEL = "gemini-2.5-flash"

# 注意: `claude-3-7-sonnet-latest` は 2026-02-19 に提供終了(retire)しています。
# リクエストは 404 になる可能性があるため、環境変数 CLAUDE_MODEL で差し替え可能に
# しています。現行モデルへ移行する場合は `claude-sonnet-5` を推奨します。
CLAUDE_MODEL = os.environ.get("CLAUDE_MODEL", "claude-3-7-sonnet-latest")

# 各動画に対する解析プロンプト
GEMINI_PROMPT = (
    "この動画はCTガイド下 腎凍結療法の操作手順の一部です。"
    "画面上の操作、手元の動き、確認項目などを時系列で具体的に箇条書きで要約してください。"
)

# マニュアル統合の指示
CLAUDE_INSTRUCTION = (
    "提供された全動画の要約テキストを統合・整理し、新人放射線技師や医師が参照できる"
    "『CTガイド下 腎凍結療法(Cryoablation)標準作業マニュアル』を作成してください。"
    "目次、事前準備、CT撮影・位置決め、凍結サイクル操作、注意・リスク管理の章立てにし、"
    "読みやすいMarkdown形式で出力してください。"
)


# ---------------------------------------------------------------------------
# 動画ファイルの検索
# ---------------------------------------------------------------------------

def find_video_files() -> list[Path]:
    """videos/ フォルダ内の動画ファイルを名前順で取得する。"""
    if not VIDEOS_DIR.exists():
        print(f"エラー: 動画フォルダが見つかりません: {VIDEOS_DIR}")
        print("`videos` フォルダを作成し、動画ファイルを配置してください。")
        return []

    videos = sorted(
        p for p in VIDEOS_DIR.iterdir()
        if p.is_file() and p.suffix.lower() in VIDEO_EXTENSIONS
    )
    return videos


# ---------------------------------------------------------------------------
# ステップ1: Gemini による動画解析
# ---------------------------------------------------------------------------

def analyze_videos(videos: list[Path]) -> list[dict]:
    """各動画を Gemini に送信し、要約テキストを取得する。"""
    client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
    results: list[dict] = []
    total = len(videos)

    for i, video_path in enumerate(videos, start=1):
        print(f"動画 {i}/{total} を解析中... ({video_path.name})")

        try:
            # 動画を Files API にアップロード
            uploaded = client.files.upload(file=str(video_path))

            # アップロード後、動画は処理(PROCESSING)状態になる。
            # ACTIVE になるまで待機してからモデルに渡す。
            while uploaded.state.name == "PROCESSING":
                time.sleep(2)
                uploaded = client.files.get(name=uploaded.name)

            if uploaded.state.name == "FAILED":
                raise RuntimeError(f"Gemini でのファイル処理に失敗しました: {video_path.name}")

            # モデルに動画とプロンプトを送信
            response = client.models.generate_content(
                model=GEMINI_MODEL,
                contents=[uploaded, GEMINI_PROMPT],
            )
            summary = (response.text or "").strip()

            # 使用済みファイルはサーバーから削除(任意)
            try:
                client.files.delete(name=uploaded.name)
            except Exception:
                pass

            results.append({
                "index": i,
                "filename": video_path.name,
                "summary": summary,
            })
            print(f"  -> 完了 ({len(summary)} 文字)")

        except Exception as exc:  # noqa: BLE001
            print(f"  -> エラー: {exc}")
            results.append({
                "index": i,
                "filename": video_path.name,
                "summary": "",
                "error": str(exc),
            })

    return results


# ---------------------------------------------------------------------------
# ステップ2: Claude によるマニュアル統合
# ---------------------------------------------------------------------------

def build_context(results: list[dict]) -> str:
    """全動画の要約を1つのコンテキストテキストに集約する。"""
    parts: list[str] = []
    for item in results:
        summary = item.get("summary", "").strip()
        if not summary:
            continue
        parts.append(
            f"## 動画 {item['index']}: {item['filename']}\n{summary}"
        )
    return "\n\n".join(parts)


def generate_manual(context: str) -> str:
    """集約した要約を Claude に渡してマニュアルを生成する。"""
    client = anthropic.Anthropic(api_key=os.environ["ANTHROPIC_API_KEY"])

    user_message = (
        f"{CLAUDE_INSTRUCTION}\n\n"
        f"以下は各動画の要約テキストです:\n\n{context}"
    )

    print("Claude によるマニュアル統合を実行中...")

    # 出力が長くなる可能性があるためストリーミングを使用する
    text_parts: list[str] = []
    with client.messages.stream(
        model=CLAUDE_MODEL,
        max_tokens=8192,
        system=(
            "あなたはインターベンショナルラジオロジー(IVR)の教育を担当する"
            "経験豊富な放射線技師です。正確で実践的な標準作業手順書を作成します。"
        ),
        messages=[{"role": "user", "content": user_message}],
    ) as stream:
        for text in stream.text_stream:
            text_parts.append(text)

    return "".join(text_parts).strip()


# ---------------------------------------------------------------------------
# メイン
# ---------------------------------------------------------------------------

def main() -> int:
    load_dotenv()

    # API キーの確認
    missing = [k for k in ("GEMINI_API_KEY", "ANTHROPIC_API_KEY") if not os.environ.get(k)]
    if missing:
        print(f"エラー: 環境変数が設定されていません: {', '.join(missing)}")
        print(".env ファイル(.env.example を参照)または環境変数で設定してください。")
        return 1

    # 動画の検索
    videos = find_video_files()
    if not videos:
        print("解析対象の動画が見つかりませんでした。")
        return 1

    print(f"{len(videos)} 件の動画を検出しました。\n")

    # ステップ1: Gemini で動画解析
    results = analyze_videos(videos)

    # 抽出結果を JSON として保存
    EXTRACTED_JSON.write_text(
        json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"\n抽出結果を保存しました: {EXTRACTED_JSON}")

    # 要約が1件も取得できなかった場合は中断
    context = build_context(results)
    if not context:
        print("有効な要約が得られなかったため、マニュアル生成を中止します。")
        return 1

    # ステップ2: Claude でマニュアル統合
    manual = generate_manual(context)

    # ステップ3: 出力
    OUTPUT_MANUAL.write_text(manual, encoding="utf-8")
    print(f"\n完了しました。マニュアルを書き出しました: {OUTPUT_MANUAL}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
