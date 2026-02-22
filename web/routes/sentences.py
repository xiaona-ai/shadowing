"""
句子收藏 API
"""

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlmodel import Session, select

from web.auth import ensure_article_access, get_current_user
from web.database import Article, SentenceBookmark, User, get_session

router = APIRouter(prefix='/api/sentences', tags=['sentences'])


class BookmarkRequest(BaseModel):
	article_id: int
	sentence_idx: int
	remove: bool = False
	note: str | None = None


@router.post('/bookmark')
async def toggle_bookmark(
	body: BookmarkRequest,
	session: Session = Depends(get_session),
	current_user: User = Depends(get_current_user),
):
	"""收藏/取消收藏句子"""
	article = session.get(Article, body.article_id)
	if not article:
		return {'success': False, 'message': '文章不存在'}
	ensure_article_access(current_user, article.owner_id)

	existing = session.exec(
		select(SentenceBookmark).where(
			SentenceBookmark.owner_id == current_user.id,
			SentenceBookmark.article_id == body.article_id,
			SentenceBookmark.sentence_idx == body.sentence_idx,
		)
	).first()

	if body.remove:
		if existing:
			session.delete(existing)
			session.commit()
		return {'success': True, 'bookmarked': False}
	else:
		if existing:
			if body.note is not None:
				existing.note = body.note.strip()[:500] if body.note and body.note.strip() else None
				session.add(existing)
				session.commit()
			return {'success': True, 'bookmarked': True, 'id': existing.id}
		bm = SentenceBookmark(
			owner_id=current_user.id,
			article_id=body.article_id,
			sentence_idx=body.sentence_idx,
			note=body.note.strip()[:500] if body.note and body.note.strip() else None,
		)
		session.add(bm)
		session.commit()
		session.refresh(bm)
		return {'success': True, 'bookmarked': True, 'id': bm.id}


class UpdateBookmarkNoteRequest(BaseModel):
	note: str = ''


@router.post('/{bookmark_id}/note')
async def update_bookmark_note(
	bookmark_id: int,
	body: UpdateBookmarkNoteRequest,
	session: Session = Depends(get_session),
	current_user: User = Depends(get_current_user),
):
	"""更新句子收藏备注"""
	bm = session.get(SentenceBookmark, bookmark_id)
	if not bm:
		return {'success': False, 'message': '收藏不存在'}
	if bm.owner_id != current_user.id:
		return {'success': False, 'message': '无权操作'}

	note = body.note.strip()[:500] if body.note and body.note.strip() else None
	bm.note = note
	session.add(bm)
	session.commit()
	return {'success': True, 'note': note or ''}


class EditSentenceRequest(BaseModel):
	article_id: int
	sentence_idx: int
	new_text: str


@router.post('/edit')
async def edit_sentence(
	body: EditSentenceRequest,
	session: Session = Depends(get_session),
	current_user: User = Depends(get_current_user),
):
	"""编辑句子文本（修正 Whisper 转录错误）"""
	article = session.get(Article, body.article_id)
	if not article:
		return {'success': False, 'message': '文章不存在'}
	ensure_article_access(current_user, article.owner_id)
	sentences = article.get_sentences()
	if body.sentence_idx < 0 or body.sentence_idx >= len(sentences):
		return {'success': False, 'message': '句子索引无效'}
	sentences[body.sentence_idx]['text'] = body.new_text.strip()
	article.set_sentences(sentences)
	session.add(article)
	session.commit()
	return {'success': True}


@router.get('/bookmarks/{article_id}')
async def get_bookmarks(
	article_id: int,
	session: Session = Depends(get_session),
	current_user: User = Depends(get_current_user),
):
	"""获取文章的所有收藏句子索引"""
	article = session.get(Article, article_id)
	if not article:
		return {'success': False, 'message': '文章不存在'}
	ensure_article_access(current_user, article.owner_id)

	bookmarks = session.exec(
		select(SentenceBookmark).where(
			SentenceBookmark.article_id == article_id,
			SentenceBookmark.owner_id == current_user.id,
		)
	).all()
	return {
		'success': True,
		'indices': [b.sentence_idx for b in bookmarks],
	}


@router.get('/list')
async def list_bookmarks(
	q: str = Query(default=''),
	article_id: int | None = Query(default=None),
	limit: int = Query(default=500, ge=1, le=2000),
	session: Session = Depends(get_session),
	current_user: User = Depends(get_current_user),
):
	"""获取当前用户的句子收藏列表（支持搜索）"""
	stmt = (
		select(SentenceBookmark)
		.where(SentenceBookmark.owner_id == current_user.id)
		.order_by(SentenceBookmark.created_at.desc())
		.limit(limit)
	)
	if article_id is not None:
		stmt = stmt.where(SentenceBookmark.article_id == article_id)

	bookmarks = list(session.exec(stmt).all())
	if not bookmarks:
		return {'success': True, 'rows': []}

	article_ids = sorted({b.article_id for b in bookmarks})
	article_rows = list(session.exec(select(Article).where(Article.id.in_(article_ids))).all())
	article_map = {a.id: a for a in article_rows if a.id is not None}

	needle = q.strip().lower()
	rows = []
	for bm in bookmarks:
		article = article_map.get(bm.article_id)
		if not article:
			continue
		if current_user.role != 'admin' and article.owner_id != current_user.id:
			continue

		sentences = article.get_sentences()
		sentence_text = ''
		start_ms = 0
		end_ms = 0
		if 0 <= bm.sentence_idx < len(sentences):
			sentence = sentences[bm.sentence_idx]
			sentence_text = str(sentence.get('text', '')).strip()
			start_ms = int(sentence.get('start') or 0)
			end_ms = int(sentence.get('end') or 0)

		if needle:
			if (
				needle not in sentence_text.lower()
				and needle not in (article.title or '').lower()
				and needle not in (bm.note or '').lower()
			):
				continue

		rows.append(
			{
				'id': bm.id,
				'article_id': bm.article_id,
				'article_title': article.title,
				'article_source': article.source_name or '',
				'audio_file': article.audio_file or '',
				'sentence_idx': bm.sentence_idx,
				'sentence_text': sentence_text,
				'start_ms': start_ms,
				'end_ms': end_ms,
				'note': bm.note or '',
				'created_at': bm.created_at.isoformat(),
			}
		)

	return {'success': True, 'rows': rows}
