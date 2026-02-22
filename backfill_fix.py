"""重新翻译有问题的文章（翻译全为空的）"""
import asyncio, json, sqlite3, os, sys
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

DB = Path(__file__).parent / 'data' / 'shadowing.db'

async def main():
    conn = sqlite3.connect(str(DB))
    conn.row_factory = sqlite3.Row
    
    rows = conn.execute("""
        SELECT id, title, sentences_json, translations_json FROM articles 
        WHERE sentences_json IS NOT NULL AND sentences_json != ''
    """).fetchall()
    
    for row in rows:
        trans = json.loads(row['translations_json']) if row['translations_json'] else []
        non_empty = sum(1 for t in trans if t)
        sentences = json.loads(row['sentences_json'])
        
        if non_empty >= len(sentences) * 0.5:
            print(f"Skip #{row['id']} '{row['title'][:40]}' - {non_empty}/{len(sentences)} OK")
            continue
        
        print(f"\nProcessing #{row['id']} '{row['title'][:40]}' ({len(sentences)} sentences, {non_empty} had translations)...")
        
        result = await analyze_article(sentences)
        ok = sum(1 for t in result['translations'] if t)
        
        conn.execute(
            "UPDATE articles SET translations_json=?, difficulty=?, difficulty_label=?, recommended_json=? WHERE id=?",
            (json.dumps(result['translations'], ensure_ascii=False), result['difficulty'],
             result['difficulty_label'], json.dumps(result['recommended_segments']), row['id'])
        )
        conn.commit()
        print(f"✅ #{row['id']}: {result['difficulty']} | {ok}/{len(sentences)} translated")
    
    conn.close()
    print("\nDone!")

asyncio.run(main())
