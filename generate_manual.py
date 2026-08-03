#!/usr/bin/env python3
"""CTガイド下 腎凍結療法 医療用マニュアル 自動生成スクリプト

`videos` フォルダ内のすべての動画を Google Gemini で解析して要約し、
その要約を Anthropic Claude で統合・構造化して `manual.md` を生成します。

処理の流れ:
  1. videos/ 内の動画ファイル(.mp4, .mov 等)を検索
  2. google-genai (gemini-2.5-flash) で各動画を時系列に要約
  3. 要約結果を extracted_texts.json に保存
  4. anthropic (claude-3-7-sonnet-latest) で全要約を1つのマニュアルへ統合
  5. manual.md に書き出し

必要な環境変数(.env からも読み込み可能):
  GEMINI_API_KEY     : Google Gemini API キー
  ANTHROPIC_API_KEY  : Anthropic Claude API キー
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

# --- 依存ライブラリ ----------------------------------------------------------
# .env を使う場合は python-dotenv が読み込む(未インストールでも環境変数があれば動作)
try:
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:
    pass

from google import genai
import anthropic


# --- 設定 --------------------------------------------------------------------
VIDEOS_DIR = Path("videos")
OUTPUT_MANUAL = Path("manual.md")
EXTRACTED_TEXTS_JSON = Path("extracted_texts.json")

# 対応する動画拡張子
VIDEO_EXTENSIONS = {".mp4", ".mov", ".avi", ".mkv", ".webm", ".m4v", ".mpg", ".mpeg"}

GEMINI_MODEL = "gemini-2.5-flash"
# 注意: claude-3-7-sonnet-latest は要件で指定されたモデルです。
# Claude Sonnet 3.7 は 2026-02-19 に提供終了予定/済みのため、動作しない場合は
# `claude-sonnet-5` など現行モデルへの変更を検討してください。
CLAUDE_MODEL = "claude-3-7-sonnet-latest"

# 各動画に与えるプロンプト
VIDEO_PROMPT = (
    "この動画はCTガイド下 腎凍結療法の操作手順の一部です。"
    "画面上の操作、手元の動き、確認項目などを時系列で具体的に箇条書きで要約してください。"
)

# マニュアル統合の指示
MANUAL_INSTRUCTION = (
    "提供された全動画の要約テキストを統合・整理し、新人放射線技師や医師が参照できる"
    "『CTガイド下 腎凍結療法(Cryoablation)標準作業マニュアル』を作成してください。"
    "目次、事前準備、CT撮影・位置決め、凍結サイクル操作、注意・リスク管理の章立てにし、"
    "読みやすいMarkdown形式で出力してください。"
)


# --- 動画検索 ----------------------------------------------------------------
def find_videos(videos_dir: Path) -> list[Path]:
    """videos フォルダ内の動画ファイルを再帰的に検索して昇順で返す。"""
    if not videos_dir.exists():
        print(f"エラー: '{videos_dir}' フォルダが見つかりません。", file=sys.stderr)
        return []

    videos = [
        p
        for p in sorted(videos_dir.rglob("*"))
        if p.is_file() and p.suffix.lower() in VIDEO_EXTENSIONS
    ]
    return videos


# --- 動画解析 (Gemini) -------------------------------------------------------
def analyze_video(client: genai.Client, video_path: Path) -> str:
    """1本の動画を Gemini にアップロードして解析し、要約テキストを返す。"""
    # 動画をアップロード
    uploaded = client.files.upload(file=str(video_path))

    # アップロード後、動画は非同期で処理される。処理完了まで待機する。
    while uploaded.state.name == "PROCESSING":
        print("    ...動画を処理中(Gemini 側)しばらくお待ちください")
        time.sleep(5)
        uploaded = client.files.get(name=uploaded.name)

    if uploaded.state.name == "FAILED":
        raise RuntimeError(f"Gemini 側での動画処理に失敗しました: {video_path.name}")

    # 動画の内容をテキスト化
    response = client.models.generate_content(
        model=GEMINI_MODEL,
        contents=[uploaded, VIDEO_PROMPT],
    )

    # 後片付け(アップロード済みファイルを削除)
    try:
        client.files.delete(name=uploaded.name)
    except Exception:
        pass  # 削除失敗は致命的ではないため無視

    return response.text or ""


def analyze_all_videos(videos: list[Path]) -> list[dict]:
    """全動画を解析し、[{"file": ..., "summary": ...}, ...] を返す。"""
    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        print(
            "エラー: 環境変数 GEMINI_API_KEY が設定されていません。",
            file=sys.stderr,
        )
        sys.exit(1)

    client = genai.Client(api_key=api_key)

    results: list[dict] = []
    total = len(videos)
    for i, video_path in enumerate(videos, start=1):
        print(f"動画 {i}/{total} を解析中... ({video_path.name})")
        try:
            summary = analyze_video(client, video_path)
            results.append({"file": str(video_path), "summary": summary})
            print(f"    ✓ 解析完了 ({len(summary)} 文字)")
        except Exception as exc:
            print(f"    ✗ 解析失敗: {exc}", file=sys.stderr)
            results.append({"file": str(video_path), "summary": "", "error": str(exc)})

    return results


# --- マニュアル統合 (Claude) -------------------------------------------------
def build_manual(extracted: list[dict]) -> str:
    """全動画の要約を1つのコンテキストに集約し、Claude でマニュアルを生成する。"""
    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        print(
            "エラー: 環境変数 ANTHROPIC_API_KEY が設定されていません。",
            file=sys.stderr,
        )
        sys.exit(1)

    client = anthropic.Anthropic(api_key=api_key)

    # 全動画の要約を1つのテキストに集約
    sections = []
    for i, item in enumerate(extracted, start=1):
        summary = item.get("summary", "").strip()
        if not summary:
            continue
        sections.append(f"## 動画 {i}: {Path(item['file']).name}\n{summary}")

    if not sections:
        print("エラー: 有効な動画要約が1件もありません。", file=sys.stderr)
        sys.exit(1)

    aggregated = "\n\n".join(sections)

    user_content = (
        f"{MANUAL_INSTRUCTION}\n\n"
        f"--- 以下、各動画の要約テキスト ---\n\n{aggregated}"
    )

    print("Claude でマニュアルを統合・構造化中...")

    # 出力が長くなり得るためストリーミングで受け取る(タイムアウト回避)
    manual_parts: list[str] = []
    with client.messages.stream(
        model=CLAUDE_MODEL,
        max_tokens=8000,
        messages=[{"role": "user", "content": user_content}],
    ) as stream:
        for text in stream.text_stream:
            manual_parts.append(text)

    return "".join(manual_parts)


# --- メイン ------------------------------------------------------------------
def main() -> None:
    print("=== CTガイド下 腎凍結療法 マニュアル自動生成 ===\n")

    # 1. 動画検索
    videos = find_videos(VIDEOS_DIR)
    if not videos:
        print("動画ファイルが見つかりませんでした。処理を終了します。", file=sys.stderr)
        sys.exit(1)
    print(f"{len(videos)} 件の動画を検出しました。\n")

    # 2-3. 動画解析 + 要約を JSON に保存
    extracted = analyze_all_videos(videos)
    EXTRACTED_TEXTS_JSON.write_text(
        json.dumps(extracted, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"\n要約結果を '{EXTRACTED_TEXTS_JSON}' に保存しました。\n")

    # 4. マニュアル統合
    manual = build_manual(extracted)

    # 5. manual.md に書き出し
    OUTPUT_MANUAL.write_text(manual, encoding="utf-8")
    print(f"\n✓ マニュアルを '{OUTPUT_MANUAL}' に書き出しました。")


if __name__ == "__main__":
    main()
