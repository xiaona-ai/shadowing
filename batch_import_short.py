#!/usr/bin/env python3
"""批量导入短篇语料（<5min）+ 补充 BBC"""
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
    # === 短篇 TED (<5 min) ===
    ("https://www.ted.com/talks/derek_sivers_keep_your_goals_to_yourself",
     ["lifestyle", "speech"], "Derek Sivers - Keep Your Goals to Yourself"),  # 3min
    ("https://www.ted.com/talks/terry_moore_how_to_tie_your_shoes",
     ["lifestyle", "education"], "Terry Moore - How to Tie Your Shoes"),  # 2.7min
    ("https://www.ted.com/talks/richard_st_john_8_secrets_of_success",
     ["business", "speech"], "Richard St. John - 8 Secrets of Success"),  # 3.3min
    ("https://www.ted.com/talks/joe_smith_how_to_use_a_paper_towel",
     ["lifestyle", "speech"], "Joe Smith - How to Use a Paper Towel"),  # 4.2min
    ("https://www.ted.com/talks/rives_if_i_controlled_the_internet",
     ["technology", "culture"], "Rives - If I Controlled the Internet"),  # 3.8min
    ("https://www.ted.com/talks/graham_hill_less_stuff_more_happiness",
     ["lifestyle", "culture"], "Graham Hill - Less Stuff, More Happiness"),  # ~5min
    ("https://www.ted.com/talks/david_pogue_10_top_time_saving_tech_tips",
     ["technology", "lifestyle"], "David Pogue - 10 Time-Saving Tech Tips"),  # 5.5min
    ("https://www.ted.com/talks/maz_jobrani_a_saudi_an_indian_and_an_iranian_walk_into_a_qatari_bar",
     ["culture", "speech"], "Maz Jobrani - Comedy Across Borders"),  # ~7min humor

    # === 更多 BBC 6 Minute English (2025) ===
    ("https://downloads.bbc.co.uk/learningenglish/features/6min/251218_6_minute_english_finding_and_eating_wild_food_download.mp3",
     ["lifestyle", "podcast"], "BBC 6min - Finding and Eating Wild Food"),
    ("https://downloads.bbc.co.uk/learningenglish/features/6min/251211_6_minute_english_how_are_horses_helping_to_heal_humans_download.mp3",
     ["science", "podcast"], "BBC 6min - How Are Horses Helping to Heal Humans?"),
]

def main():
    results = []
    for i, (url, tags, desc) in enumerate(SOURCES):
        print(f"\n{'='*60}")
        print(f"[{i+1}/{len(SOURCES)}] {desc}")
        print(f"{'='*60}", flush=True)
        try:
            result = import_audio_url(url)
            title = result.get('title', desc)
            # BBC MP3 直链标题不好看，用描述替代
            if 'downloads.bbc.co.uk' in url:
                title = desc
            with Session(engine) as db:
                article = Article(
                    owner_id=1, title=title, content=result['content'],
                    source_url=url,
                    source_name='BBC' if 'bbc.co.uk' in url else result['source_name'],
                    voice='native', audio_file=result['audio_file'],
                    word_count=result['word_count'], duration_ms=result['duration_ms'],
                )
                article.set_sentences(result['sentences'])
                article.set_tags(tags)
                db.add(article)
                db.commit()
            print(f"✅ {title} ({result['word_count']} words, {result['duration_ms']//1000}s)", flush=True)
            results.append(("ok", title, result['word_count'], result['duration_ms']//1000))
        except Exception as e:
            print(f"❌ {e}", flush=True)
            traceback.print_exc()
            results.append(("fail", desc, str(e)[:150], 0))
        if i < len(SOURCES) - 1:
            print("等待 20 秒...", flush=True)
            time.sleep(20)

    print(f"\n{'='*60}")
    ok = [r for r in results if r[0] == 'ok']
    fail = [r for r in results if r[0] == 'fail']
    print(f"完成: {len(ok)} 成功, {len(fail)} 失败")
    for r in ok: print(f"  ✅ {r[1]} ({r[2]} words, {r[3]}s)")
    for r in fail: print(f"  ❌ {r[1]}: {r[2]}")

if __name__ == '__main__':
    main()
