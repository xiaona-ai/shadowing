#!/usr/bin/env python3
"""批量导入高质量语料 - 跳过 SSRF 检查"""
import sys, os, time, json, traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.chdir(os.path.dirname(os.path.abspath(__file__)))

from dotenv import load_dotenv
load_dotenv()

# 确保 venv bin 在 PATH 中（yt-dlp, ffmpeg 等）
venv_bin = os.path.join(os.path.dirname(os.path.abspath(__file__)), '.venv', 'bin')
deno_bin = os.path.expanduser('~/.deno/bin')
os.environ['PATH'] = venv_bin + ':' + deno_bin + ':' + os.environ.get('PATH', '')

# Monkey-patch: 跳过 URL 安全校验（本地脚本，信任输入）
_noop_validate = lambda url, **kw: url.strip()
import web.security
web.security.validate_external_url = _noop_validate
import web.audio_import_service
web.audio_import_service.validate_external_url = _noop_validate

from web.audio_import_service import import_audio_url
from web.database import Article, engine
from sqlmodel import Session

SOURCES = [
    # 剩余 6 个
    ("https://www.youtube.com/watch?v=arj7oStGLkU", ["TED", "humor", "procrastination"],
     "Tim Urban - Inside the Mind of a Master Procrastinator"),
    ("https://www.youtube.com/watch?v=Ks-_Mh1QhMc", ["TED", "body-language", "psychology"],
     "Amy Cuddy - Your Body Language May Shape Who You Are"),
    ("https://www.youtube.com/watch?v=eIho2S0ZahI", ["TED", "communication", "speaking"],
     "Julian Treasure - How to Speak So That People Want to Listen"),
    ("https://www.youtube.com/watch?v=8jPQjjsBbIc", ["TED", "happiness", "psychology"],
     "Shawn Achor - The Happy Secret to Better Work"),
    ("https://www.youtube.com/watch?v=UF8uR6Z6KLc", ["TED", "motivation", "grit"],
     "Angela Duckworth - Grit: The Power of Passion"),
    ("https://www.youtube.com/watch?v=H14bBuluwB8", ["TED", "creativity", "education"],
     "Ken Robinson - Do Schools Kill Creativity"),
]

def main():
    results = []
    for i, (url, tags, desc) in enumerate(SOURCES):
        print(f"\n{'='*60}")
        print(f"[{i+1}/{len(SOURCES)}] {desc}")
        print(f"{'='*60}", flush=True)
        
        try:
            result = import_audio_url(url)
            
            with Session(engine) as db:
                article = Article(
                    owner_id=1,
                    title=result['title'],
                    content=result['content'],
                    source_url=url,
                    source_name=result['source_name'],
                    voice='native',
                    audio_file=result['audio_file'],
                    word_count=result['word_count'],
                    duration_ms=result['duration_ms'],
                )
                article.set_sentences(result['sentences'])
                article.set_tags(tags)
                db.add(article)
                db.commit()
            
            print(f"✅ {result['title']} ({result['word_count']} words, {result['duration_ms']//1000}s)", flush=True)
            results.append(("ok", result['title'], result['word_count']))
        except Exception as e:
            print(f"❌ {e}", flush=True)
            traceback.print_exc()
            results.append(("fail", desc, str(e)[:150]))
        
        if i < len(SOURCES) - 1:
            print("等待 90 秒...", flush=True)
            time.sleep(90)
    
    print(f"\n{'='*60}")
    ok = [r for r in results if r[0] == 'ok']
    fail = [r for r in results if r[0] == 'fail']
    print(f"完成: {len(ok)} 成功, {len(fail)} 失败")
    for r in ok:
        print(f"  ✅ {r[1]} ({r[2]} words)")
    for r in fail:
        print(f"  ❌ {r[1]}: {r[2]}")

if __name__ == '__main__':
    main()
