#!/usr/bin/env python3
"""
動画群から医療用マニュアル（Markdown）を自動生成するスクリプト。

処理の流れ:
  1. videos/ フォルダ内の動画を Google Gemini (gemini-2.5-flash) で解析し、
     各動画の操作手順を時系列の箇条書きに要約する。
  2. 全動画の要約を Anthropic Claude (claude-3-7-sonnet-latest) に渡し、
     『CTガイド下 腎凍結療法（Cryoablation）標準作業マニュアル』へ統合・構造化する。
  3. 結果を manual.md に書き出す。

環境変数:
  GEMINI_API_KEY     … Google Gemini API キー
  ANTHROPIC_API_KEY  … Anthropic Claude API キー
  （.env ファイルがあれば自動で読み込む）
"""

from __future__ import annotations

import os
import sys
import time
import json
from pathlib import Path

# --- 設定 -------------------------------------------------------------------

VIDEO_DIR = Path("videos")
VIDEO_EXTENSIONS = {".mp4", ".mov", ".avi", ".mkv", ".webm", ".m4v", ".mpeg", ".mpg"}

EXTRACTED_TEXTS_PATH = Path("extracted_texts.json")
OUTPUT_PATH = Path("manual.md")

# モデルは環境変数で上書き可能にしておく（モデル名の変更・リタイアに備える）。
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash")
CLAUDE_MODEL = os.environ.get("CLAUDE_MODEL", "claude-3-7-sonnet-latest")

GEMINI_PROMPT = (
    "この動画はCTガイド下 腎凍結療法の操作手順の一部です。"
    "画面上の操作、手元の動き、確認項目などを時系列で具体的に箇条書きで要約してください。"
)

CLAUDE_INSTRUCTION = (
    "提供された全動画の要約テキストを統合・整理し、"
    "新人放射線技師や医師が参照できる"
    "『CTガイド下 腎凍結療法（Cryoablation）標準作業マニュアル』を作成してください。"
    "目次、事前準備、CT撮影・位置決め、凍結サイクル操作、注意・リスク管理の章立てにし、"
    "読みやすいMarkdown形式で出力してください。"
)


# --- .env 読み込み（python-dotenv があれば利用、無ければ自前で簡易パース） ----

def load_env() -> None:
    """.env があれば環境変数へ読み込む。python-dotenv が無くても動くようにする。"""
    try:
        from dotenv import load_dotenv  # type: ignore

        load_dotenv()
        return
    except ImportError:
        pass

    env_path = Path(".env")
    if not env_path.exists():
        return
    for raw in env_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        # 既に環境変数がある場合は上書きしない。
        os.environ.setdefault(key, value)


# --- 動画ファイルの探索 -----------------------------------------------------

def find_videos() -> list[Path]:
    if not VIDEO_DIR.exists():
        print(f"[エラー] 動画フォルダが見つかりません: {VIDEO_DIR.resolve()}")
        return []
    videos = sorted(
        p for p in VIDEO_DIR.iterdir()
        if p.is_file() and p.suffix.lower() in VIDEO_EXTENSIONS
    )
    return videos


# --- Gemini による動画解析 --------------------------------------------------

def analyze_videos_with_gemini(videos: list[Path]) -> list[dict]:
    """各動画を Gemini に送信し、要約テキストを取得する。"""
    from google import genai  # google-genai（最新SDK）

    api_key = os.environ.get("GEMINI_API_KEY")
    if not api_key:
        print("[エラー] 環境変数 GEMINI_API_KEY が設定されていません。")
        sys.exit(1)

    client = genai.Client(api_key=api_key)

    results: list[dict] = []
    total = len(videos)

    for index, video_path in enumerate(videos, start=1):
        print(f"動画 {index}/{total} を解析中... ({video_path.name})")

        try:
            # 1) 動画を Files API へアップロード
            uploaded = client.files.upload(file=str(video_path))

            # 2) 動画の処理完了（ACTIVE）を待つ
            while uploaded.state.name == "PROCESSING":
                print("  … アップロード後の処理待ち中")
                time.sleep(5)
                uploaded = client.files.get(name=uploaded.name)

            if uploaded.state.name == "FAILED":
                raise RuntimeError(f"Gemini 側での動画処理に失敗しました: {video_path.name}")

            # 3) 動画とプロンプトを送信して要約を取得
            response = client.models.generate_content(
                model=GEMINI_MODEL,
                contents=[uploaded, GEMINI_PROMPT],
            )
            summary = (response.text or "").strip()

            # 4) アップロードした一時ファイルを削除（任意）
            try:
                client.files.delete(name=uploaded.name)
            except Exception:
                pass

        except Exception as exc:  # noqa: BLE001 - 1本失敗しても全体は続行
            print(f"  [警告] 解析に失敗しました: {exc}")
            summary = ""

        results.append({"video": video_path.name, "summary": summary})

        # 途中経過を都度保存しておく（長時間処理の保険）。
        EXTRACTED_TEXTS_PATH.write_text(
            json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8"
        )

    print(f"解析結果を {EXTRACTED_TEXTS_PATH} に保存しました。")
    return results


# --- Claude によるマニュアル統合 -------------------------------------------

def build_manual_with_claude(extracted: list[dict]) -> str:
    """全動画の要約を統合し、マニュアル本文（Markdown）を生成する。"""
    import anthropic

    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        print("[エラー] 環境変数 ANTHROPIC_API_KEY が設定されていません。")
        sys.exit(1)

    client = anthropic.Anthropic(api_key=api_key)

    # 全要約を1つのコンテキストに集約する。
    sections = []
    for i, item in enumerate(extracted, start=1):
        summary = item.get("summary", "").strip()
        if not summary:
            continue
        sections.append(f"## 動画 {i}: {item['video']}\n{summary}")

    if not sections:
        print("[エラー] 有効な要約テキストが1件もありません。マニュアルを生成できません。")
        sys.exit(1)

    combined = "\n\n".join(sections)

    user_message = (
        f"{CLAUDE_INSTRUCTION}\n\n"
        "----- 以下は各動画の要約テキストです -----\n\n"
        f"{combined}"
    )

    print("Claude によるマニュアル統合・構造化を実行中...")

    # 出力が長くなるためストリーミングで受け取り、最終メッセージを取得する。
    with client.messages.stream(
        model=CLAUDE_MODEL,
        max_tokens=16000,
        messages=[{"role": "user", "content": user_message}],
    ) as stream:
        final_message = stream.get_final_message()

    manual_text = "".join(
        block.text for block in final_message.content if block.type == "text"
    ).strip()

    return manual_text


# --- メイン -----------------------------------------------------------------

def main() -> None:
    load_env()

    videos = find_videos()
    if not videos:
        print("解析対象の動画が見つかりませんでした。videos/ フォルダに動画を配置してください。")
        sys.exit(1)

    print(f"{len(videos)} 件の動画を検出しました。")

    extracted = analyze_videos_with_gemini(videos)

    manual_text = build_manual_with_claude(extracted)

    OUTPUT_PATH.write_text(manual_text, encoding="utf-8")
    print(f"マニュアルを生成しました: {OUTPUT_PATH.resolve()}")


if __name__ == "__main__":
    main()
