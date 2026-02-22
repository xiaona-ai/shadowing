"""
页面路由
"""

from datetime import date, timedelta

import sqlalchemy
from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlmodel import Session, func, select

from web.auth import get_optional_user
from web.config import ARTICLE_TAG_OPTIONS, ARTICLE_TAG_VALUES, BASE_DIR, VOICE_OPTIONS
from web.database import Article, PracticeLog, SentenceBookmark, User, WordBook, get_session

router = APIRouter(tags=['pages'])
templates = Jinja2Templates(directory=str(BASE_DIR / 'web' / 'templates'))


def _ctx(request: Request, current_user: User, **kwargs):
	return {
		'request': request,
		'current_user': current_user,
		**kwargs,
	}


@router.get('/login', response_class=HTMLResponse)
async def login_page(request: Request, current_user: User | None = Depends(get_optional_user)):
	"""登录页"""
	if current_user:
		return RedirectResponse('/', status_code=302)
	return templates.TemplateResponse('login.html', {'request': request})


@router.get('/', response_class=HTMLResponse)
async def index(
	request: Request,
	session: Session = Depends(get_session),
	current_user: User | None = Depends(get_optional_user),
	owner_id: int | None = None,
	source: str | None = None,
	difficulty: str | None = None,
	tag: str | None = None,
	q: str | None = None,
):
	"""首页 — 文章库"""
	if not current_user:
		return RedirectResponse('/login', status_code=302)

	owner_options: list[tuple[int, str]] = []
	owner_map: dict[int, str] = {}
	selected_owner_id: int | None = None
	selected_source = (source or '').strip()
	selected_difficulty = (difficulty or '').strip().upper()
	selected_tag = (tag or '').strip().lower()
	search_query = (q or '').strip()

	allowed_difficulties = {'A1', 'A2', 'B1', 'B2', 'C1', 'C2'}
	if selected_difficulty not in allowed_difficulties:
		selected_difficulty = ''
	if selected_tag not in ARTICLE_TAG_VALUES:
		selected_tag = ''

	scope_conditions = []

	if current_user.role == 'admin':
		user_rows = list(session.exec(select(User.id, User.username).order_by(User.username.asc())).all())
		owner_options = [(uid, username) for uid, username in user_rows]
		owner_map = {uid: username for uid, username in user_rows}

		if owner_id is not None:
			selected_owner_id = owner_id
			scope_conditions.append(Article.owner_id == owner_id)
	else:
		scope_conditions.append(Article.owner_id == current_user.id)

	filters = list(scope_conditions)
	if selected_source:
		filters.append(Article.source_name == selected_source)
	if selected_difficulty:
		filters.append(Article.difficulty == selected_difficulty)
	if selected_tag:
		filters.append(Article.tags_json.like(f'%"{selected_tag}"%'))
	if search_query:
		needle = f'%{search_query.lower()}%'
		filters.append(
			sqlalchemy.or_(
				sqlalchemy.func.lower(Article.title).like(needle),
				sqlalchemy.func.lower(Article.content).like(needle),
				sqlalchemy.func.lower(sqlalchemy.func.coalesce(Article.source_name, '')).like(needle),
			)
		)

	articles_query = select(Article)
	for condition in filters:
		articles_query = articles_query.where(condition)

	if current_user.role == 'admin' and selected_owner_id is None:
		articles_query = articles_query.order_by(Article.created_at.desc()).limit(100)
	else:
		articles_query = articles_query.order_by(Article.is_favorite.desc(), Article.created_at.desc()).limit(100)
	articles = list(session.exec(articles_query).all())

	source_query = select(Article.source_name).where(Article.source_name.is_not(None))
	difficulty_query = select(Article.difficulty).where(Article.difficulty.is_not(None))
	for condition in scope_conditions:
		source_query = source_query.where(condition)
		difficulty_query = difficulty_query.where(condition)
	sources = sorted({name for name in session.exec(source_query).all() if name})
	difficulty_order = {'A1': 1, 'A2': 2, 'B1': 3, 'B2': 4, 'C1': 5, 'C2': 6}
	difficulties = sorted(
		{d for d in session.exec(difficulty_query).all() if d},
		key=lambda x: difficulty_order.get(x, 999),
	)

	word_count = session.exec(
		select(func.count(WordBook.id)).where(
			WordBook.owner_id == current_user.id,
			WordBook.mastered == False,
		)
	).one()
	return templates.TemplateResponse(
		'index.html',
		_ctx(
			request,
			current_user,
			articles=articles,
			word_count=word_count,
			owner_options=owner_options,
			owner_map=owner_map,
			selected_owner_id=selected_owner_id,
			sources=sources,
			difficulties=difficulties,
			tag_options=ARTICLE_TAG_OPTIONS,
			tag_label_map={value: label for value, label in ARTICLE_TAG_OPTIONS},
			selected_source=selected_source,
			selected_difficulty=selected_difficulty,
			selected_tag=selected_tag,
			search_query=search_query,
		),
	)


@router.get('/add', response_class=HTMLResponse)
async def add_page(request: Request, current_user: User | None = Depends(get_optional_user)):
	"""添加文章页面"""
	if not current_user:
		return RedirectResponse('/login', status_code=302)
	return templates.TemplateResponse(
		'add.html',
		_ctx(
			request,
			current_user,
			voices=VOICE_OPTIONS,
			tag_options=ARTICLE_TAG_OPTIONS,
		),
	)


@router.get('/practice/{article_id}', response_class=HTMLResponse)
async def practice_page(
	article_id: int,
	request: Request,
	session: Session = Depends(get_session),
	current_user: User | None = Depends(get_optional_user),
):
	"""练习页面 — 只传元数据，句子通过 API 异步加载"""
	if not current_user:
		return RedirectResponse('/login', status_code=302)

	article = session.get(Article, article_id)
	if not article:
		return HTMLResponse('<h1>文章不存在</h1>', status_code=404)
	if current_user.role != 'admin' and article.owner_id != current_user.id:
		return HTMLResponse('<h1>文章不存在</h1>', status_code=404)

	return templates.TemplateResponse(
		'practice.html',
		_ctx(
			request,
			current_user,
			article=article,
		),
	)


@router.get('/wordbook', response_class=HTMLResponse)
async def wordbook_page(
	request: Request,
	session: Session = Depends(get_session),
	current_user: User | None = Depends(get_optional_user),
):
	"""生词本页面"""
	if not current_user:
		return RedirectResponse('/login', status_code=302)

	words = list(
		session.exec(
			select(WordBook)
			.where(WordBook.owner_id == current_user.id)
			.order_by(WordBook.mastered.asc(), WordBook.word.asc())
			.limit(500)
		).all()
	)
	return templates.TemplateResponse(
		'wordbook.html',
		_ctx(
			request,
			current_user,
			words=words,
		),
	)


@router.get('/sentence-bookmarks', response_class=HTMLResponse)
async def sentence_bookmarks_page(
	request: Request,
	session: Session = Depends(get_session),
	current_user: User | None = Depends(get_optional_user),
):
	"""句子收藏页面"""
	if not current_user:
		return RedirectResponse('/login', status_code=302)

	article_ids = list(
		session.exec(
			select(SentenceBookmark.article_id)
			.where(SentenceBookmark.owner_id == current_user.id)
			.distinct()
		).all()
	)
	article_options = []
	if article_ids:
		articles = list(
			session.exec(select(Article).where(Article.id.in_(article_ids)).order_by(Article.created_at.desc())).all()
		)
		for article in articles:
			if article.id is None:
				continue
			if current_user.role != 'admin' and article.owner_id != current_user.id:
				continue
			article_options.append({'id': article.id, 'title': article.title})

	return templates.TemplateResponse(
		'sentence_bookmarks.html',
		_ctx(
			request,
			current_user,
			article_options=article_options,
		),
	)


@router.get('/flashcard', response_class=HTMLResponse)
async def flashcard_page(
	request: Request,
	session: Session = Depends(get_session),
	current_user: User | None = Depends(get_optional_user),
):
	"""闪卡复习页面"""
	if not current_user:
		return RedirectResponse('/login', status_code=302)

	words = list(
		session.exec(
			select(WordBook)
			.where(
				WordBook.owner_id == current_user.id,
				WordBook.mastered == False,
			)
			.order_by(WordBook.created_at.desc())
			.limit(100)
		).all()
	)

	words_data = [
		{
			'id': w.id,
			'word': w.word,
			'phonetic': w.phonetic or '',
			'pos': w.pos or '',
			'definition': w.definition or '',
			'context_sentence': w.context_sentence or '',
		}
		for w in words
	]
	return templates.TemplateResponse(
		'flashcard.html',
		_ctx(
			request,
			current_user,
			words=words_data,
		),
	)


@router.get('/stats', response_class=HTMLResponse)
async def stats_page(
	request: Request,
	session: Session = Depends(get_session),
	current_user: User | None = Depends(get_optional_user),
):
	"""学习统计页"""
	if not current_user:
		return RedirectResponse('/login', status_code=302)

	today = date.today()

	today_seconds = session.exec(
		select(func.coalesce(func.sum(PracticeLog.duration_seconds), 0)).where(
			PracticeLog.owner_id == current_user.id,
			sqlalchemy.cast(PracticeLog.created_at, sqlalchemy.Date) == today,
		)
	).one()

	total_seconds = session.exec(
		select(func.coalesce(func.sum(PracticeLog.duration_seconds), 0)).where(PracticeLog.owner_id == current_user.id)
	).one()

	practiced_articles = session.exec(
		select(func.count(func.distinct(PracticeLog.article_id))).where(PracticeLog.owner_id == current_user.id)
	).one()

	mastered_words = session.exec(
		select(func.count(WordBook.id)).where(
			WordBook.owner_id == current_user.id,
			WordBook.mastered == True,
		)
	).one()
	total_words = session.exec(select(func.count(WordBook.id)).where(WordBook.owner_id == current_user.id)).one()

	days = []
	for i in range(6, -1, -1):
		d = today - timedelta(days=i)
		secs = session.exec(
			select(func.coalesce(func.sum(PracticeLog.duration_seconds), 0)).where(
				PracticeLog.owner_id == current_user.id,
				sqlalchemy.cast(PracticeLog.created_at, sqlalchemy.Date) == d,
			)
		).one()
		days.append({'date': d.strftime('%m/%d'), 'seconds': secs})

	max_seconds = max((d['seconds'] for d in days), default=1) or 1

	return templates.TemplateResponse(
		'stats.html',
		_ctx(
			request,
			current_user,
			today_seconds=today_seconds,
			total_seconds=total_seconds,
			practiced_articles=practiced_articles,
			mastered_words=mastered_words,
			total_words=total_words,
			days=days,
			max_seconds=max_seconds,
		),
	)


@router.get('/admin/users', response_class=HTMLResponse)
async def admin_users_page(request: Request, current_user: User | None = Depends(get_optional_user)):
	"""管理员用户管理页"""
	if not current_user:
		return RedirectResponse('/login', status_code=302)
	if current_user.role != 'admin':
		return RedirectResponse('/', status_code=302)

	return templates.TemplateResponse(
		'admin_users.html',
		_ctx(request, current_user),
	)
