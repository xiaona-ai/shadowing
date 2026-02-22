"""
练习 API 路由
"""

from datetime import datetime, timedelta

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from web.auth import ensure_article_access, get_current_user
from web.database import Article, PracticeLog, SentenceBookmark, User, WordBook, get_session

router = APIRouter(prefix='/api/practice', tags=['practice'])


class PracticeLogRequest(BaseModel):
	article_id: int
	duration_seconds: int = 0
	sentences_practiced: int = 0
	session_id: str = ''


@router.post('/log')
async def save_practice_log(
	body: PracticeLogRequest,
	session: Session = Depends(get_session),
	current_user: User = Depends(get_current_user),
):
	"""保存练习记录"""
	if body.duration_seconds < 5 or body.sentences_practiced < 1:
		return {'success': True}

	article = session.get(Article, body.article_id)
	if not article:
		return {'success': False, 'message': '文章不存在'}
	ensure_article_access(current_user, article.owner_id)

	clean_session_id = body.session_id.strip()[:64]
	if clean_session_id:
		# 有 session_id 时做严格幂等：同一文章+同一会话只记一次
		existing = session.exec(
			select(PracticeLog).where(
				PracticeLog.owner_id == current_user.id,
				PracticeLog.article_id == body.article_id,
				PracticeLog.session_id == clean_session_id,
			)
		).first()
		if existing:
			updated = False
			if body.duration_seconds > existing.duration_seconds:
				existing.duration_seconds = body.duration_seconds
				updated = True
			if body.sentences_practiced > existing.sentences_practiced:
				existing.sentences_practiced = body.sentences_practiced
				updated = True
			if updated:
				session.add(existing)
				session.commit()
			return {'success': True, 'deduped': True}
	else:
		# 无 session_id 时按近时段近似去重，降低重复 beacon 污染
		latest = session.exec(
			select(PracticeLog)
			.where(
				PracticeLog.owner_id == current_user.id,
				PracticeLog.article_id == body.article_id,
			)
			.order_by(PracticeLog.created_at.desc())
			.limit(1)
		).first()
		if latest:
			delta = datetime.now() - latest.created_at
			if delta < timedelta(minutes=2):
				similar_duration = abs(latest.duration_seconds - body.duration_seconds) <= 3
				if similar_duration and latest.sentences_practiced == body.sentences_practiced:
					return {'success': True, 'deduped': True}

	log = PracticeLog(
		owner_id=current_user.id,
		article_id=body.article_id,
		session_id=clean_session_id or None,
		duration_seconds=body.duration_seconds,
		sentences_practiced=body.sentences_practiced,
	)
	session.add(log)

	# 更新文章练习次数（只在新日志时 +1）
	article.practice_count += 1
	session.add(article)

	try:
		session.commit()
	except IntegrityError:
		# 并发下可能触发唯一索引冲突，按幂等处理
		session.rollback()
		return {'success': True, 'deduped': True}
	return {'success': True}


@router.get('/sentences/{article_id}')
async def get_sentences(
	article_id: int,
	session: Session = Depends(get_session),
	current_user: User = Depends(get_current_user),
):
	"""获取文章句子列表（含时间戳、翻译、收藏等全部数据）"""
	import json

	article = session.get(Article, article_id)
	if not article:
		return {'success': False, 'message': '文章不存在'}
	ensure_article_access(current_user, article.owner_id)

	# 收藏单词（仅当前文章 + 全局词条，避免全表扫描）
	word_rows = session.exec(
		select(WordBook.word, WordBook.pos).where(
			WordBook.owner_id == current_user.id,
			or_(WordBook.article_id == article_id, WordBook.article_id.is_(None))
		)
	).all()
	saved_words = {word: (pos or '') for word, pos in word_rows}

	# 收藏句子
	bookmarks = session.exec(
		select(SentenceBookmark).where(
			SentenceBookmark.article_id == article_id,
			SentenceBookmark.owner_id == current_user.id,
		)
	).all()
	bookmarked_indices = [b.sentence_idx for b in bookmarks]

	# AI 数据
	translations = []
	recommended = []
	if article.translations_json:
		try: translations = json.loads(article.translations_json)
		except: pass
	if article.recommended_json:
		try: recommended = json.loads(article.recommended_json)
		except: pass

	return {
		'success': True,
		'sentences': article.get_sentences(),
		'audio_file': article.audio_file,
		'title': article.title,
		'saved_words': saved_words,
		'bookmarked_indices': bookmarked_indices,
		'translations': translations,
		'recommended': recommended,
	}
