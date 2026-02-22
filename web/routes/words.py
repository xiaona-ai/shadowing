"""
生词本 & 词典 API
"""

import hashlib
import sqlite3
import subprocess

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlmodel import Session, select

from web.auth import ensure_article_access, get_current_user
from web.config import AUDIO_DIR, DATA_DIR, DEFAULT_VOICE
from web.database import Article, User, WordBook, get_session
from web.tts_service import generate_audio

router = APIRouter(prefix='/api/words', tags=['words'])

# 本地英汉词典（ECDICT SQLite）
_dict_conn = None
DICT_DB_PATH = DATA_DIR / 'ecdict.db'
CLIPS_DIR = DATA_DIR / 'word_clips'
CLIPS_DIR.mkdir(exist_ok=True)
CLIP_PADDING_MS = 120
CLIP_MIN_MS = 1200
CLIP_MAX_MS = 4800
CLIP_TRIM_FILTER = (
	'silenceremove=start_periods=1:start_silence=0.12:start_threshold=-42dB,'
	'areverse,'
	'silenceremove=start_periods=1:start_silence=0.12:start_threshold=-42dB,'
	'areverse'
)


def _build_clip_window(start_ms: int, end_ms: int) -> tuple[int, int]:
	"""计算句子片段的起始与时长（控制上限，避免过长）"""
	s = max(0, int(start_ms))
	e = max(s + 1, int(end_ms))
	raw = max(200, e - s)

	if raw + CLIP_PADDING_MS * 2 <= CLIP_MAX_MS:
		clip_start_ms = max(0, s - CLIP_PADDING_MS)
		clip_duration_ms = max(CLIP_MIN_MS, raw + CLIP_PADDING_MS * 2)
	else:
		clip_duration_ms = CLIP_MAX_MS
		center_ms = (s + e) // 2
		clip_start_ms = max(0, center_ms - clip_duration_ms // 2)

	return clip_start_ms, clip_duration_ms


def _estimate_focus_ratio(word: str, sentence_text: str) -> float:
	"""估算单词在句子中的相对位置，范围 [0.1, 0.9]"""
	clean_word = (word or '').strip().lower()
	clean_sent = (sentence_text or '').strip().lower()
	if not clean_word or not clean_sent:
		return 0.5

	pos = clean_sent.find(clean_word)
	if pos < 0:
		return 0.5

	center = pos + len(clean_word) / 2
	ratio = center / max(len(clean_sent), 1)
	return min(0.9, max(0.1, ratio))


def _get_dict():
	global _dict_conn
	if _dict_conn is None and DICT_DB_PATH.exists():
		_dict_conn = sqlite3.connect(str(DICT_DB_PATH), check_same_thread=False)
		_dict_conn.row_factory = sqlite3.Row
	return _dict_conn


class AddWordRequest(BaseModel):
	word: str
	context_sentence: str = ''
	article_id: int = 0
	sentence_start_ms: int = 0  # 句子在音频中的起始时间
	sentence_end_ms: int = 0  # 句子在音频中的结束时间


@router.get('/lookup')
async def lookup_word(word: str = Query(...), current_user: User = Depends(get_current_user)):
	"""查词典 — 本地 ECDICT 英汉词典，毫秒级响应"""
	_ = current_user
	clean = word.strip().lower()
	if not clean or len(clean) < 2:
		return {'success': False, 'message': '请输入有效单词'}

	conn = _get_dict()
	if not conn:
		return {'success': False, 'message': '词典未加载'}

	row = conn.execute('SELECT word, phonetic, pos, translation FROM dict WHERE word = ?', (clean,)).fetchone()

	if not row:
		# 尝试去掉常见后缀查原形
		for suffix in ['s', 'es', 'ed', 'd', 'ing', 'er', 'est', 'ly', 'tion', 'ness']:
			if clean.endswith(suffix) and len(clean) > len(suffix) + 2:
				stem = clean[: -len(suffix)]
				row = conn.execute('SELECT word, phonetic, pos, translation FROM dict WHERE word = ?', (stem,)).fetchone()
				if row:
					break
		# 尝试 -ied → -y, -ies → -y
		if not row and clean.endswith('ied'):
			row = conn.execute(
				'SELECT word, phonetic, pos, translation FROM dict WHERE word = ?', (clean[:-3] + 'y',)
			).fetchone()
		if not row and clean.endswith('ies'):
			row = conn.execute(
				'SELECT word, phonetic, pos, translation FROM dict WHERE word = ?', (clean[:-3] + 'y',)
			).fetchone()

	if not row:
		return {'success': False, 'message': f'未找到 "{word}" 的释义'}

	# 解析翻译
	translation = row['translation'] or ''
	phonetic = row['phonetic'] or ''
	pos_raw = row['pos'] or ''

	# 解析词性和含义（ECDICT 格式: "n. 名词\nvt. 动词"）
	meanings = []
	if translation:
		for line in translation.split('\n'):
			line = line.strip()
			if not line:
				continue
			# 尝试提取词性前缀 "n. xxx" / "vt. xxx"
			parts = line.split('.', 1)
			if len(parts) == 2 and len(parts[0]) <= 6:
				pos = parts[0].strip() + '.'
				defn = parts[1].strip().rstrip(',;')
				meanings.append({'pos': pos, 'definitions': [defn]})
			else:
				meanings.append({'pos': '', 'definitions': [line]})

	# 提取主词性（用于收藏着色）
	primary_pos = ''
	if pos_raw:
		# ECDICT pos 格式: "v:100/n:50" 等
		p = pos_raw.lower().split('/')[0].strip()
		# 去掉频率数字 "v:100" → "v"
		p = p.split(':')[0].strip()
		# 映射简写到全称
		pos_map = {'n': 'noun', 'v': 'verb', 'a': 'adjective', 'r': 'adverb', 'adj': 'adjective', 'adv': 'adverb', 'vt': 'verb', 'vi': 'verb'}
		primary_pos = pos_map.get(p, p)

	return {
		'success': True,
		'word': clean,
		'phonetic': phonetic,
		'audio': '',  # 本地词典无音频
		'meanings': meanings,
		'primary_pos': primary_pos,
	}


def _extract_sentence_clip(
	article_id: int,
	start_ms: int,
	end_ms: int,
	session: Session,
	word: str = '',
	sentence_text: str = '',
) -> str | None:
	"""从文章音频中提取句子片段"""
	try:
		article = session.get(Article, article_id)
		if not article or not article.audio_file:
			return None

		audio_path = AUDIO_DIR / article.audio_file
		if not audio_path.exists():
			return None

		clip_start_ms, clip_duration_ms = _build_clip_window(start_ms, end_ms)
		raw_duration = max(200, int(end_ms) - int(start_ms))
		if raw_duration > CLIP_MAX_MS:
			focus_ratio = _estimate_focus_ratio(word, sentence_text)
			focus_ms = int(start_ms + raw_duration * focus_ratio)
			clip_start_ms = max(0, focus_ms - clip_duration_ms // 2)

		# 生成唯一文件名
		clip_hash = hashlib.md5(
			f'{article.audio_file}:{clip_start_ms}:{clip_duration_ms}:clip_v2'.encode()
		).hexdigest()[:12]
		clip_filename = f'{clip_hash}.mp3'
		clip_path = CLIPS_DIR / clip_filename

		if clip_path.exists():
			return clip_filename

		start_sec = clip_start_ms / 1000
		duration_sec = clip_duration_ms / 1000

		# 第一阶段：提取并裁掉头尾静音，尽量保证片段更紧凑
		result = subprocess.run(
			[
				'ffmpeg', '-y',
				'-ss', str(start_sec), '-t', str(duration_sec),
				'-i', str(audio_path),
				'-af', CLIP_TRIM_FILTER,
				'-acodec', 'libmp3lame', '-q:a', '4',
				str(clip_path),
			],
			capture_output=True,
			timeout=15,
		)

		# 回退：如果静音滤镜失败，使用基础切片
		if result.returncode != 0 or not clip_path.exists() or clip_path.stat().st_size < 800:
			subprocess.run(
				[
					'ffmpeg', '-y',
					'-ss', str(start_sec), '-t', str(duration_sec),
					'-i', str(audio_path),
					'-acodec', 'libmp3lame', '-q:a', '4',
					str(clip_path),
				],
				capture_output=True,
				timeout=12,
			)

		# 最终时长保护：超长则再裁到上限
		if clip_path.exists() and clip_path.stat().st_size >= 800:
			final_duration = CLIP_MAX_MS / 1000
			subprocess.run(
				[
					'ffmpeg', '-y',
					'-i', str(clip_path),
					'-t', str(final_duration),
					'-acodec', 'copy',
					str(clip_path),
				],
				capture_output=True,
				timeout=10,
			)

		return clip_filename if clip_path.exists() else None
	except Exception as e:
		print(f'[CLIP] Error: {e}')
		return None


@router.get('/{word_id}/audio')
async def get_word_audio(
	word_id: int,
	session: Session = Depends(get_session),
	current_user: User = Depends(get_current_user),
):
	"""获取生词发音：优先句子片段，缺失时回退单词 TTS"""
	word = session.get(WordBook, word_id)
	if not word:
		return {'success': False, 'message': '单词不存在'}
	if word.owner_id != current_user.id and current_user.role != 'admin':
		return {'success': False, 'message': '无权访问'}

	if word.sentence_clip:
		clip_path = CLIPS_DIR / word.sentence_clip
		if clip_path.exists():
			return {'success': True, 'audio_url': f'/clips/{word.sentence_clip}', 'source': 'clip'}

	word_text = (word.word or '').strip()
	if not word_text:
		return {'success': False, 'message': '单词内容为空'}

	try:
		tts = await generate_audio(word_text, DEFAULT_VOICE)
		audio_file = tts.get('audio_file', '')
		if audio_file:
			return {'success': True, 'audio_url': f'/audio/{audio_file}', 'source': 'tts'}
		return {'success': False, 'message': '发音生成失败'}
	except Exception as e:
		print(f'[WORD AUDIO] Error: {e}')
		return {'success': False, 'message': '发音生成失败，请稍后重试'}


@router.post('/save')
async def save_word(
	body: AddWordRequest,
	session: Session = Depends(get_session),
	current_user: User = Depends(get_current_user),
):
	"""保存到生词本 — 同步查本地词典，毫秒级完成"""
	clean = body.word.lower().strip()

	# 查重
	existing = session.exec(
		select(WordBook).where(
			WordBook.owner_id == current_user.id,
			WordBook.word == clean,
		)
	).first()
	if existing:
		return {'success': True, 'message': '已在生词本中', 'id': existing.id}

	if body.article_id:
		article = session.get(Article, body.article_id)
		if not article:
			return {'success': False, 'message': '文章不存在'}
		ensure_article_access(current_user, article.owner_id)

	# 从本地词典获取释义
	definition = ''
	phonetic = ''
	pos = ''

	conn = _get_dict()
	if conn:
		row = conn.execute('SELECT phonetic, pos, translation FROM dict WHERE word = ?', (clean,)).fetchone()
		if row:
			phonetic = row['phonetic'] or ''
			pos = (row['pos'] or '').split('/')[0].split(':')[0].strip()
			pos_map = {'n': 'noun', 'v': 'verb', 'a': 'adjective', 'r': 'adverb', 'adj': 'adjective', 'adv': 'adverb', 'vt': 'verb', 'vi': 'verb'}
			pos = pos_map.get(pos, pos)
			definition = row['translation'] or ''

	word = WordBook(
		owner_id=current_user.id,
		word=clean,
		phonetic=phonetic,
		pos=pos or None,
		definition=definition[:1000] if definition else None,
		context_sentence=body.context_sentence[:1000] if body.context_sentence else None,
		article_id=body.article_id if body.article_id else None,
	)

	# 提取句子音频片段（如果有时间戳）
	if body.article_id and body.sentence_start_ms and body.sentence_end_ms:
		clip_file = _extract_sentence_clip(
			body.article_id,
			body.sentence_start_ms,
			body.sentence_end_ms,
			session,
			word=clean,
			sentence_text=body.context_sentence,
		)
		if clip_file:
			word.sentence_clip = clip_file

	session.add(word)
	session.commit()
	session.refresh(word)
	return {'success': True, 'id': word.id}


@router.post('/{word_id}/master')
async def toggle_master(
	word_id: int,
	session: Session = Depends(get_session),
	current_user: User = Depends(get_current_user),
):
	"""切换已掌握"""
	word = session.get(WordBook, word_id)
	if not word:
		return {'success': False}
	if word.owner_id != current_user.id and current_user.role != 'admin':
		return {'success': False, 'message': '无权操作'}
	word.mastered = not word.mastered
	session.add(word)
	session.commit()
	return {'success': True, 'mastered': word.mastered}


@router.get('/export')
async def export_words(
	format: str = 'csv',
	session: Session = Depends(get_session),
	current_user: User = Depends(get_current_user),
):
	"""导出生词"""
	words = session.exec(
		select(WordBook).where(WordBook.owner_id == current_user.id).order_by(WordBook.word)
	).all()
	if format == 'csv':
		import csv, io
		output = io.StringIO()
		writer = csv.writer(output)
		writer.writerow(['word', 'phonetic', 'pos', 'definition', 'context_sentence', 'mastered'])
		for w in words:
			writer.writerow([w.word, w.phonetic or '', w.pos or '', w.definition or '', w.context_sentence or '', w.mastered])
		from fastapi.responses import Response
		return Response(content=output.getvalue(), media_type='text/csv', headers={'Content-Disposition': 'attachment; filename=wordbook.csv'})


@router.delete('/{word_id}')
async def delete_word(
	word_id: int,
	session: Session = Depends(get_session),
	current_user: User = Depends(get_current_user),
):
	"""删除生词"""
	word = session.get(WordBook, word_id)
	if not word:
		return {'success': False}
	if word.owner_id != current_user.id and current_user.role != 'admin':
		return {'success': False, 'message': '无权操作'}
	# 删除关联音频片段
	if word.sentence_clip:
		clip_path = CLIPS_DIR / word.sentence_clip
		if clip_path.exists():
			clip_path.unlink()
	session.delete(word)
	session.commit()
	return {'success': True}
