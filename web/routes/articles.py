"""
文章 API 路由
"""

import asyncio
import json

from fastapi import APIRouter, BackgroundTasks, Depends
from pydantic import BaseModel
from sqlalchemy import or_
from sqlmodel import Session, select

from web.auth import ensure_article_access, get_current_user
from web.ai_service import analyze_article
from web.article_service import clean_text_for_tts, extract_article_from_url
from web.audio_import_service import import_audio_url
from web.config import ARTICLE_TAG_VALUES, DATA_DIR
from web.database import Article, PracticeLog, SentenceBookmark, User, WordBook, engine, get_session
from web.tts_service import generate_audio

router = APIRouter(prefix='/api/articles', tags=['articles'])


CLIPS_DIR = DATA_DIR / 'word_clips'


def _normalize_tags(tags: list[str] | None) -> list[str]:
	"""标准化标签：只允许固定列表，去重并限制数量"""
	if not tags:
		return []

	result = []
	seen = set()
	for raw in tags:
		tag = str(raw).strip().lower()
		if not tag or tag not in ARTICLE_TAG_VALUES or tag in seen:
			continue
		result.append(tag)
		seen.add(tag)
		if len(result) >= 5:
			break
	return result


async def _enrich_with_ai(article_id: int, sentences: list[dict]):
	"""后台调用 AI 分析文章并回写数据库（不阻塞接口）"""
	try:
		result = await analyze_article(sentences)

		with Session(engine) as session:
			article = session.get(Article, article_id)
			if not article:
				return

			article.translations_json = json.dumps(result['translations'], ensure_ascii=False)
			article.difficulty = result['difficulty']
			article.difficulty_label = result['difficulty_label']
			article.recommended_json = json.dumps(result['recommended_segments'])
			session.add(article)
			session.commit()
	except Exception as e:
		print(f'[AI] Enrichment failed (non-blocking): {e}')


def _cleanup_clip_if_unused(clip_name: str, article_id: int, session: Session):
	"""删除不再被其他文章引用的句子片段文件"""
	if not clip_name:
		return

	still_used = session.exec(
		select(WordBook.id).where(
			WordBook.sentence_clip == clip_name,
			or_(WordBook.article_id != article_id, WordBook.article_id.is_(None)),
		)
	).first()
	if still_used:
		return

	clip_path = CLIPS_DIR / clip_name
	if clip_path.exists():
		clip_path.unlink()


class AddByUrlRequest(BaseModel):
	url: str
	voice: str = 'en-US-AriaNeural'
	tags: list[str] | None = None


class AddByTextRequest(BaseModel):
	title: str
	content: str
	voice: str = 'en-US-AriaNeural'
	tags: list[str] | None = None


@router.post('/add-by-url')
async def add_by_url(
	body: AddByUrlRequest,
	background_tasks: BackgroundTasks,
	session: Session = Depends(get_session),
	current_user: User = Depends(get_current_user),
):
	"""从 URL 导入文章"""
	try:
		result = extract_article_from_url(body.url)
	except Exception as e:
		print(f'[API] URL extract error: {e}')
		result = None

	if not result:
		return {'success': False, 'message': '无法提取文章内容，请检查 URL 或改用粘贴文本'}

	# 生成音频
	clean_text = clean_text_for_tts(result['content'])
	try:
		audio_result = await generate_audio(clean_text, body.voice)
	except Exception as e:
		return {'success': False, 'message': f'音频生成失败: {str(e)[:100]}'}

	article = Article(
		owner_id=current_user.id,
		title=result['title'],
		content=result['content'],
		source_url=body.url,
		source_name=result['source_name'],
		voice=body.voice,
		audio_file=audio_result['audio_file'],
		word_count=result['word_count'],
		duration_ms=audio_result['duration_ms'],
	)
	article.set_sentences(audio_result['sentences'])
	article.set_tags(_normalize_tags(body.tags))

	session.add(article)
	session.commit()
	session.refresh(article)

	# AI 分析（翻译+难度+推荐片段）改为后台任务，避免阻塞请求
	background_tasks.add_task(_enrich_with_ai, article.id, audio_result['sentences'])

	return {'success': True, 'article_id': article.id, 'title': article.title}


@router.post('/add-by-text')
async def add_by_text(
	body: AddByTextRequest,
	background_tasks: BackgroundTasks,
	session: Session = Depends(get_session),
	current_user: User = Depends(get_current_user),
):
	"""粘贴文本导入"""
	if not body.content.strip():
		return {'success': False, 'message': '内容不能为空'}

	clean_text = clean_text_for_tts(body.content)
	try:
		audio_result = await generate_audio(clean_text, body.voice)
	except Exception as e:
		return {'success': False, 'message': f'音频生成失败: {str(e)[:100]}'}

	article = Article(
		owner_id=current_user.id,
		title=body.title or clean_text[:50] + '...',
		content=body.content,
		source_name='Custom',
		voice=body.voice,
		audio_file=audio_result['audio_file'],
		word_count=len(body.content.split()),
		duration_ms=audio_result['duration_ms'],
	)
	article.set_sentences(audio_result['sentences'])
	article.set_tags(_normalize_tags(body.tags))

	session.add(article)
	session.commit()
	session.refresh(article)

	background_tasks.add_task(_enrich_with_ai, article.id, audio_result['sentences'])

	return {'success': True, 'article_id': article.id, 'title': article.title}


class AddByAudioUrlRequest(BaseModel):
	url: str
	tags: list[str] | None = None


@router.post('/add-by-audio-url')
async def add_by_audio_url(
	body: AddByAudioUrlRequest,
	background_tasks: BackgroundTasks,
	session: Session = Depends(get_session),
	current_user: User = Depends(get_current_user),
):
	"""从 YouTube/播客/TED 等导入真人音频"""
	try:
		result = await asyncio.to_thread(import_audio_url, body.url)
	except Exception as e:
		return {'success': False, 'message': f'导入失败: {str(e)[:200]}'}

	article = Article(
		owner_id=current_user.id,
		title=result['title'],
		content=result['content'],
		source_url=body.url,
		source_name=result['source_name'],
		voice='native',  # 标记为真人音频
		audio_file=result['audio_file'],
		word_count=result['word_count'],
		duration_ms=result['duration_ms'],
	)
	article.set_sentences(result['sentences'])
	article.set_tags(_normalize_tags(body.tags))

	session.add(article)
	session.commit()
	session.refresh(article)

	background_tasks.add_task(_enrich_with_ai, article.id, result['sentences'])

	return {'success': True, 'article_id': article.id, 'title': article.title}


class UpdateTagsRequest(BaseModel):
	tags: list[str] | None = None


@router.post('/{article_id}/tags')
async def update_article_tags(
	article_id: int,
	body: UpdateTagsRequest,
	session: Session = Depends(get_session),
	current_user: User = Depends(get_current_user),
):
	"""更新文章标签"""
	article = session.get(Article, article_id)
	if not article:
		return {'success': False, 'message': '文章不存在'}
	ensure_article_access(current_user, article.owner_id)

	tags = _normalize_tags(body.tags)
	article.set_tags(tags)
	session.add(article)
	session.commit()
	return {'success': True, 'tags': tags}


@router.delete('/{article_id}')
async def delete_article(
	article_id: int,
	session: Session = Depends(get_session),
	current_user: User = Depends(get_current_user),
):
	"""删除文章"""
	article = session.get(Article, article_id)
	if not article:
		return {'success': False, 'message': '文章不存在'}
	ensure_article_access(current_user, article.owner_id)

	# 删除音频文件
	if article.audio_file:
		from web.config import AUDIO_DIR
		audio_path = AUDIO_DIR / article.audio_file
		if audio_path.exists():
			audio_path.unlink()
		# 删除缓存的元数据
		meta_path = audio_path.with_suffix('.json')
		if meta_path.exists():
			meta_path.unlink()

	# 清理关联生词 + 句子片段
	words = list(
		session.exec(
			select(WordBook).where(
				WordBook.article_id == article_id,
				WordBook.owner_id == article.owner_id,
			)
		).all()
	)
	for word in words:
		if word.sentence_clip:
			_cleanup_clip_if_unused(word.sentence_clip, article_id, session)
		session.delete(word)

	# 清理关联练习记录和句子收藏
	for log in session.exec(
		select(PracticeLog).where(
			PracticeLog.article_id == article_id,
			PracticeLog.owner_id == article.owner_id,
		)
	).all():
		session.delete(log)
	for bm in session.exec(
		select(SentenceBookmark).where(
			SentenceBookmark.article_id == article_id,
			SentenceBookmark.owner_id == article.owner_id,
		)
	).all():
		session.delete(bm)

	session.delete(article)
	session.commit()
	return {'success': True}


@router.post('/{article_id}/favorite')
async def toggle_favorite(
	article_id: int,
	session: Session = Depends(get_session),
	current_user: User = Depends(get_current_user),
):
	"""切换收藏"""
	article = session.get(Article, article_id)
	if not article:
		return {'success': False}
	ensure_article_access(current_user, article.owner_id)
	article.is_favorite = not article.is_favorite
	session.add(article)
	session.commit()
	return {'success': True, 'is_favorite': article.is_favorite}
