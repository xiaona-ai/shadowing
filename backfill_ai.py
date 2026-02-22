"""
批量为现有文章补充 AI 翻译/难度/推荐片段
RPM 限制：5 请求/分钟
"""
import asyncio
import json
import sqlite3
import os
import sys

# 加载 .env
from pathlib import Path
env_path = Path(__file__).parent / '.env'
if env_path.exists():
    for line in env_path.read_text().splitlines():
        line = line.strip()
        if line and not line.startswith('#') and '=' in line:
            k, v = line.split('=', 1)
            os.environ.setdefault(k.strip(), v.strip())

sys.path.insert(0, str(Path(__file__).parent))
from web.ai_service import analyze_article

DB_PATH = Path(__file__).parent / 'data' / 'shadowing.db'
RPM_DELAY = 12.5  # 60s / 5 = 12s per request, add margin


async def main():
    conn = sqlite3.connect(str(DB_PATH))
    conn.row_factory = sqlite3.Row

    # 找没有翻译的文章
    rows = conn.execute(
        "SELECT id, title, sentences_json FROM articles WHERE translations_json IS NULL OR translations_json = ''"
    ).fetchall()

    print(f"Found {len(rows)} articles without AI data")

    for i, row in enumerate(rows):
        article_id = row['id']
        title = row['title']
        sentences_json = row['sentences_json']

        if not sentences_json:
            print(f"[{i+1}/{len(rows)}] Skip #{article_id} '{title[:40]}' - no sentences")
            continue

        sentences = json.loads(sentences_json)
        if not sentences:
            print(f"[{i+1}/{len(rows)}] Skip #{article_id} '{title[:40]}' - empty sentences")
            continue

        print(f"[{i+1}/{len(rows)}] Processing #{article_id} '{title[:40]}' ({len(sentences)} sentences)...")

        try:
            result = await analyze_article(sentences)

            conn.execute(
                """UPDATE articles SET
                    translations_json = ?,
                    difficulty = ?,
                    difficulty_label = ?,
                    recommended_json = ?
                WHERE id = ?""",
                (
                    json.dumps(result['translations'], ensure_ascii=False),
                    result['difficulty'],
                    result['difficulty_label'],
                    json.dumps(result['recommended_segments']),
                    article_id,
                )
            )
            conn.commit()
            print(f"  ✅ {result['difficulty']} | {len(result['translations'])} translations | {len(result['recommended_segments'])} recommended")

        except Exception as e:
            print(f"  ❌ Failed: {e}")

        # RPM 限制
        if i < len(rows) - 1:
            print(f"  ⏳ Waiting {RPM_DELAY}s (RPM limit)...")
            await asyncio.sleep(RPM_DELAY)

    conn.close()
    print("\nDone!")


if __name__ == '__main__':
    asyncio.run(main())
