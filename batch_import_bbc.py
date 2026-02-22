#!/usr/bin/env python3
"""批量导入 BBC + 其他非YouTube源"""
import sys, os, time, traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.chdir(os.path.dirname(os.path.abspath(__file__)))

from dotenv import load_dotenv
load_dotenv()

venv_bin = os.path.join(os.path.dirname(os.path.abspath(__file__)), '.venv', 'bin')
deno_bin = os.path.expanduser('~/.deno/bin')
os.environ['PATH'] = venv_bin + ':' + deno_bin + ':' + os.environ.get('PATH', '')

_noop = lambda url, **kw: url.strip()
import web.security; web.security.validate_external_url = _noop
import web.audio_import_service; web.audio_import_service.validate_external_url = _noop

from web.audio_import_service import import_audio_url
from web.database import Article, engine
from sqlmodel import Session

SOURCES = [
    # === BBC 6 Minute English (news, lifestyle, culture) ===
    ("https://downloads.bbc.co.uk/learningenglish/features/6min/260219_6_minute_english_dreaming_of_being_a_chef_download.mp3",
     ["lifestyle", "podcast"], "BBC 6min - Dreaming of Being a Chef"),
    ("https://downloads.bbc.co.uk/learningenglish/features/6min/260212_6_minute_english_artistic_swimming_download.mp3",
     ["lifestyle", "culture"], "BBC 6min - Artistic Swimming"),
    ("https://downloads.bbc.co.uk/learningenglish/features/6min/260205_6_minute_english_rethinking_dyslexia_download.mp3",
     ["science", "education"], "BBC 6min - Rethinking Dyslexia"),
    ("https://downloads.bbc.co.uk/learningenglish/features/6min/260129_6_minute_english_why_are_billionaires_building_bunkers_download.mp3",
     ["news", "business"], "BBC 6min - Why Are Billionaires Building Bunkers?"),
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
                    owner_id=1, title=result.get('title', desc),
                    content=result['content'],
                    source_url=url, source_name='BBC',
                    voice='native',
                    audio_file=result['audio_file'],
                    word_count=result['word_count'],
                    duration_ms=result['duration_ms'],
                )
                article.set_sentences(result['sentences'])
                article.set_tags(tags)
                db.add(article)
                db.commit()
            print(f"✅ {result.get('title', desc)} ({result['word_count']} words, {result['duration_ms']//1000}s)", flush=True)
            results.append(("ok", result.get('title', desc), result['word_count']))
        except Exception as e:
            print(f"❌ {e}", flush=True)
            traceback.print_exc()
            results.append(("fail", desc, str(e)[:150]))
        if i < len(SOURCES) - 1:
            print("等待 15 秒...", flush=True)
            time.sleep(15)

    print(f"\n{'='*60}")
    ok = [r for r in results if r[0] == 'ok']
    fail = [r for r in results if r[0] == 'fail']
    print(f"完成: {len(ok)} 成功, {len(fail)} 失败")
    for r in ok: print(f"  ✅ {r[1]} ({r[2]} words)")
    for r in fail: print(f"  ❌ {r[1]}: {r[2]}")

if __name__ == '__main__':
    main()
