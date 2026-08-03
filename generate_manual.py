#!/usr/bin/env python3
"""CTガイド下 腎凍結療法 マニュアル自動生成スクリプト

`videos` フォルダ内の動画群を Google Gemini API で解析し、その要約を
Anthropic Claude API で統合して、医療用の標準作業マニュアル
(`manual.md`) を Markdown 形式で自動生成します。

処理の流れ:
    1. `videos` フォルダから動画ファイルを収集
    2. 各動画を Gemini (gemini-2.5-flash) に送信して操作手順を要約
    3. 要約結果を `extracted_texts.json` に保存
    4. 全要約を Claude (claude-3-7-sonnet-latest) に渡してマニュアルを統合生成
    5. 結果を `manual.md` に書き出し
"""

from __future__ import annotations

import json
import os
import sys
import time
from pathlib import Path

# ---------------------------------------------------------------------------
# 定数設定
# ---------------------------------------------------------------------------

# 動画が格納されているフォルダ
VIDEOS_DIR = Path("videos")

# 解析対象とする動画拡張子（小文字で比較）
VIDEO_EXTENSIONS = {".mp4", ".mov", ".avi", ".mkv", ".webm", ".m4v", ".mpeg", ".mpg"}

# 中間生成物・最終出力のパス
EXTRACTED_TEXTS_PATH = Path("extracted_texts.json")
MANUAL_OUTPUT_PATH = Path("manual.md")

# 使用モデル
GEMINI_MODEL = "gemini-2.5-flash"
CLAUDE_MODEL = "claude-3-7-sonnet-latest"

# Gemini へ渡す動画要約用プロンプト
GEMINI_PROMPT = (
    "この動画はCTガイド下 腎凍結療法の操作手順の一部です。"
    "画面上の操作、手元の動き、確認項目などを時系列で具体的に"
    "箇条書きで要約してください。"
)

# Claude へ渡すマニュアル統合用プロンプト
CLAUDE_INSTRUCTION = (
    "提供された全動画の要約テキストを統合・整理し、新人放射線技師や医師が"
    "参照できる『CTガイド下 腎凍結療法（Cryoablation）標準作業マニュアル』を"
    "作成してください。目次、事前準備、CT撮影・位置決め、凍結サイクル操作、"
    "注意・リスク管理の章立てにし、読みやすいMarkdown形式で出力してください。"
)

# Gemini でのファイル処理待ちのポーリング設定
FILE_PROCESSING_POLL_INTERVAL = 5  # 秒
FILE_PROCESSING_TIMEOUT = 600  # 秒

# Claude 出力の最大トークン数
CLAUDE_MAX_TOKENS = 8000


# ---------------------------------------------------------------------------
# 環境変数の読み込み
# ---------------------------------------------------------------------------

def load_environment() -> None:
    """`.env` ファイルがあれば読み込む（python-dotenv は任意依存）。"""
    try:
        from dotenv import load_dotenv

        load_dotenv()
    except ImportError:
        # python-dotenv が無ければ OS の環境変数のみを使用する
        pass


def get_required_env(name: str) -> str:
    """必須の環境変数を取得する。無ければエラー終了する。"""
    value = os.environ.get(name)
    if not value:
        print(f"[エラー] 環境変数 {name} が設定されていません。", file=sys.stderr)
        print(
            "         .env ファイルまたは環境変数に API キーを設定してください。",
            file=sys.stderr,
        )
        sys.exit(1)
    return value


# ---------------------------------------------------------------------------
# 動画ファイルの収集
# ---------------------------------------------------------------------------

def collect_video_files(videos_dir: Path) -> list[Path]:
    """`videos_dir` 配下の動画ファイルを再帰的に収集して返す。"""
    if not videos_dir.exists():
        print(
            f"[エラー] 動画フォルダ '{videos_dir}' が見つかりません。",
            file=sys.stderr,
        )
        sys.exit(1)

    videos = [
        path
        for path in sorted(videos_dir.rglob("*"))
        if path.is_file() and path.suffix.lower() in VIDEO_EXTENSIONS
    ]
    return videos


# ---------------------------------------------------------------------------
# Gemini による動画解析
# ---------------------------------------------------------------------------

def analyze_videos_with_gemini(video_paths: list[Path], api_key: str) -> list[dict]:
    """各動画を Gemini に送信し、要約テキストのリストを返す。"""
    from google import genai

    client = genai.Client(api_key=api_key)

    results: list[dict] = []
    total = len(video_paths)

    for index, video_path in enumerate(video_paths, start=1):
        print(f"動画 {index}/{total} を解析中... ({video_path.name})")

        try:
            summary = _analyze_single_video(client, video_path)
            results.append(
                {
                    "file": str(video_path),
                    "name": video_path.name,
                    "summary": summary,
                    "status": "success",
                }
            )
        except Exception as exc:  # noqa: BLE001 - 1本の失敗で全体を止めない
            print(
                f"  [警告] '{video_path.name}' の解析に失敗しました: {exc}",
                file=sys.stderr,
            )
            results.append(
                {
                    "file": str(video_path),
                    "name": video_path.name,
                    "summary": "",
                    "status": "error",
                    "error": str(exc),
                }
            )

    return results


def _analyze_single_video(client, video_path: Path) -> str:
    """動画1本をアップロード・解析し、要約テキストを返す。"""
    # 1. 動画をアップロード
    uploaded_file = client.files.upload(file=str(video_path))

    # 2. サーバー側の処理完了 (ACTIVE) を待つ
    uploaded_file = _wait_until_active(client, uploaded_file)

    # 3. 動画＋プロンプトで要約を生成
    response = client.models.generate_content(
        model=GEMINI_MODEL,
        contents=[uploaded_file, GEMINI_PROMPT],
    )

    # 4. 後始末: アップロード済みファイルを削除（任意）
    try:
        client.files.delete(name=uploaded_file.name)
    except Exception:  # noqa: BLE001 - 削除失敗は致命的ではない
        pass

    return (response.text or "").strip()


def _wait_until_active(client, uploaded_file):
    """アップロードした動画が ACTIVE 状態になるまで待機する。"""
    elapsed = 0
    while uploaded_file.state.name == "PROCESSING":
        if elapsed >= FILE_PROCESSING_TIMEOUT:
            raise TimeoutError(
                f"動画処理がタイムアウトしました（{FILE_PROCESSING_TIMEOUT}秒）。"
            )
        time.sleep(FILE_PROCESSING_POLL_INTERVAL)
        elapsed += FILE_PROCESSING_POLL_INTERVAL
        uploaded_file = client.files.get(name=uploaded_file.name)

    if uploaded_file.state.name == "FAILED":
        raise RuntimeError("Gemini 側で動画の処理に失敗しました。")

    return uploaded_file


# ---------------------------------------------------------------------------
# 中間結果の保存・読み込み
# ---------------------------------------------------------------------------

def save_extracted_texts(results: list[dict], path: Path) -> None:
    """解析結果を JSON として保存する。"""
    path.write_text(
        json.dumps(results, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"解析結果を '{path}' に保存しました。")


def build_combined_context(results: list[dict]) -> str:
    """全動画の要約を1つのコンテキスト文字列に集約する。"""
    sections: list[str] = []
    for index, item in enumerate(results, start=1):
        summary = item.get("summary", "").strip()
        if not summary:
            continue
        sections.append(
            f"## 動画 {index}: {item.get('name', '')}\n\n{summary}"
        )
    return "\n\n---\n\n".join(sections)


# ---------------------------------------------------------------------------
# Claude によるマニュアル統合
# ---------------------------------------------------------------------------

def generate_manual_with_claude(combined_context: str, api_key: str) -> str:
    """全要約を Claude に渡してマニュアル Markdown を生成する。"""
    import anthropic

    client = anthropic.Anthropic(api_key=api_key)

    user_content = (
        f"{CLAUDE_INSTRUCTION}\n\n"
        "以下は各動画から抽出した操作手順の要約テキストです。\n\n"
        "----- 動画要約ここから -----\n\n"
        f"{combined_context}\n\n"
        "----- 動画要約ここまで -----"
    )

    print("Claude によるマニュアル統合を実行中...")

    message = client.messages.create(
        model=CLAUDE_MODEL,
        max_tokens=CLAUDE_MAX_TOKENS,
        system=(
            "あなたはインターベンショナルラジオロジー(IVR)分野に精通した医療"
            "ドキュメント作成の専門家です。正確で臨床的に有用な標準作業手順書を"
            "Markdown 形式で作成します。"
        ),
        messages=[{"role": "user", "content": user_content}],
    )

    # テキストブロックを結合して返す
    parts = [block.text for block in message.content if getattr(block, "type", None) == "text"]
    return "".join(parts).strip()


# ---------------------------------------------------------------------------
# メイン処理
# ---------------------------------------------------------------------------

def main() -> None:
    load_environment()

    gemini_api_key = get_required_env("GEMINI_API_KEY")
    anthropic_api_key = get_required_env("ANTHROPIC_API_KEY")

    # 1. 動画ファイルの収集
    video_paths = collect_video_files(VIDEOS_DIR)
    if not video_paths:
        print(
            f"[エラー] '{VIDEOS_DIR}' 内に動画ファイルが見つかりませんでした。",
            file=sys.stderr,
        )
        sys.exit(1)

    print(f"{len(video_paths)} 件の動画ファイルを検出しました。\n")

    # 2. Gemini で各動画を解析
    results = analyze_videos_with_gemini(video_paths, gemini_api_key)

    # 3. 中間結果を保存
    save_extracted_texts(results, EXTRACTED_TEXTS_PATH)

    # 4. 要約を集約
    combined_context = build_combined_context(results)
    if not combined_context.strip():
        print(
            "[エラー] 有効な要約が1件も得られなかったため、マニュアルを生成できません。",
            file=sys.stderr,
        )
        sys.exit(1)

    # 5. Claude でマニュアルを統合生成
    manual_markdown = generate_manual_with_claude(combined_context, anthropic_api_key)

    # 6. 出力
    MANUAL_OUTPUT_PATH.write_text(manual_markdown, encoding="utf-8")
    print(f"\n完了しました。マニュアルを '{MANUAL_OUTPUT_PATH}' に書き出しました。")


if __name__ == "__main__":
    main()
