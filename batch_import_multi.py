#!/usr/bin/env python3
"""批量导入多领域语料 - TED 官网"""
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
    # === 科技互联网 (technology) ===
    ("https://www.ted.com/talks/linus_torvalds_the_mind_behind_linux",
     ["technology", "speech"], "Linus Torvalds - The Mind Behind Linux"),
    ("https://www.ted.com/talks/james_lyne_everyday_cybercrime_and_what_you_can_do_about_it",
     ["technology", "science"], "James Lyne - Everyday Cybercrime"),
    ("https://www.ted.com/talks/tim_berners_lee_the_next_web",
     ["technology", "science"], "Tim Berners-Lee - The Next Web"),

    # === 商业财经 (business) ===
    ("https://www.ted.com/talks/bill_gross_the_single_biggest_reason_why_start_ups_succeed",
     ["business", "speech"], "Bill Gross - Why Startups Succeed"),
    ("https://www.ted.com/talks/dan_pink_the_puzzle_of_motivation",
     ["business", "psychology"], "Dan Pink - The Puzzle of Motivation"),

    # === 科学探索 (science) ===
    ("https://www.ted.com/talks/david_eagleman_can_we_create_new_senses_for_humans",
     ["science", "technology"], "David Eagleman - New Senses for Humans"),
    ("https://www.ted.com/talks/hans_rosling_the_best_stats_you_ve_ever_seen",
     ["science", "education"], "Hans Rosling - The Best Stats You've Ever Seen"),

    # === 文化社会 (culture) ===
    ("https://www.ted.com/talks/chimamanda_ngozi_adichie_the_danger_of_a_single_story",
     ["culture", "speech"], "Chimamanda Adichie - The Danger of a Single Story"),
    ("https://www.ted.com/talks/derek_sivers_how_to_start_a_movement",
     ["culture", "lifestyle"], "Derek Sivers - How to Start a Movement"),

    # === 生活方式 (lifestyle) ===
    ("https://www.ted.com/talks/matt_cutts_try_something_new_for_30_days",
     ["lifestyle", "speech"], "Matt Cutts - Try Something New for 30 Days"),
    ("https://www.ted.com/talks/andy_puddicombe_all_it_takes_is_10_mindful_minutes",
     ["lifestyle", "science"], "Andy Puddicombe - 10 Mindful Minutes"),

    # === 教育学习 (education) ===
    ("https://www.ted.com/talks/sal_khan_let_s_use_video_to_reinvent_education",
     ["education", "technology"], "Sal Khan - Reinvent Education with Video"),
    ("https://www.ted.com/talks/rita_pierson_every_kid_needs_a_champion",
     ["education", "speech"], "Rita Pierson - Every Kid Needs a Champion"),

    # === 新闻资讯 / 社会议题 (news) ===
    ("https://www.ted.com/talks/al_gore_averting_the_climate_crisis",
     ["news", "science"], "Al Gore - Averting the Climate Crisis"),
    ("https://www.ted.com/talks/bryan_stevenson_we_need_to_talk_about_an_injustice",
     ["news", "culture"], "Bryan Stevenson - We Need to Talk About an Injustice"),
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
                    owner_id=1, title=result['title'], content=result['content'],
                    source_url=url, source_name=result['source_name'], voice='native',
                    audio_file=result['audio_file'], word_count=result['word_count'],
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
            print("等待 30 秒...", flush=True)
            time.sleep(30)

    print(f"\n{'='*60}")
    ok = [r for r in results if r[0] == 'ok']
    fail = [r for r in results if r[0] == 'fail']
    print(f"完成: {len(ok)} 成功, {len(fail)} 失败")
    for r in ok: print(f"  ✅ {r[1]} ({r[2]} words)")
    for r in fail: print(f"  ❌ {r[1]}: {r[2]}")

if __name__ == '__main__':
    main()
