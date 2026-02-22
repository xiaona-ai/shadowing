"""
管理员 API
"""

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import or_
from sqlmodel import Session, func, select

from web.auth import require_admin
from web.auth_utils import hash_password
from web.config import AUDIO_DIR, DATA_DIR
from web.database import Article, PracticeLog, SentenceBookmark, User, UserSession, WordBook, get_session

router = APIRouter(prefix='/api/admin', tags=['admin'])
CLIPS_DIR = DATA_DIR / 'word_clips'


def _serialize_user(user: User, article_count: int, word_count: int, total_seconds: int) -> dict:
	return {
		'id': user.id,
		'username': user.username,
		'role': user.role,
		'is_active': user.is_active,
		'created_at': user.created_at.isoformat(),
		'article_count': article_count,
		'word_count': word_count,
		'total_seconds': total_seconds,
	}


def _active_admin_count(session: Session) -> int:
	return session.exec(
		select(func.count(User.id)).where(
			User.role == 'admin',
			User.is_active == True,
		)
	).one()


def _safe_unlink(path):
	try:
		if path.exists():
			path.unlink()
	except Exception as e:
		print(f'[ADMIN] Cleanup failed: {path} ({e})')


def _cleanup_audio_files_if_unused(audio_files: set[str], session: Session):
	for audio_file in audio_files:
		if not audio_file:
			continue
		still_used = session.exec(select(Article.id).where(Article.audio_file == audio_file)).first()
		if still_used:
			continue
		audio_path = AUDIO_DIR / audio_file
		_safe_unlink(audio_path)
		_safe_unlink(audio_path.with_suffix('.json'))


def _cleanup_clip_files_if_unused(clip_files: set[str], session: Session):
	for clip_file in clip_files:
		if not clip_file:
			continue
		still_used = session.exec(select(WordBook.id).where(WordBook.sentence_clip == clip_file)).first()
		if still_used:
			continue
		_safe_unlink(CLIPS_DIR / clip_file)


@router.get('/users')
async def list_users(
	current_user: User = Depends(require_admin),
	session: Session = Depends(get_session),
):
	"""用户列表"""
	users = session.exec(select(User).order_by(User.id.asc())).all()
	rows = []
	for u in users:
		article_count = session.exec(select(func.count(Article.id)).where(Article.owner_id == u.id)).one()
		word_count = session.exec(select(func.count(WordBook.id)).where(WordBook.owner_id == u.id)).one()
		total_seconds = session.exec(
			select(func.coalesce(func.sum(PracticeLog.duration_seconds), 0)).where(PracticeLog.owner_id == u.id)
		).one()
		rows.append(_serialize_user(u, article_count, word_count, total_seconds))
	return {'success': True, 'users': rows, 'current_user_id': current_user.id}


class CreateUserRequest(BaseModel):
	username: str
	password: str
	role: str = 'user'


@router.post('/users')
async def create_user(
	body: CreateUserRequest,
	current_user: User = Depends(require_admin),
	session: Session = Depends(get_session),
):
	"""创建用户"""
	username = body.username.strip().lower()
	role = body.role.strip().lower()
	if not username:
		return {'success': False, 'message': '用户名不能为空'}
	if role not in {'admin', 'user'}:
		return {'success': False, 'message': '角色必须是 admin 或 user'}
	if session.exec(select(User.id).where(User.username == username)).first():
		return {'success': False, 'message': '用户名已存在'}

	try:
		password_hash = hash_password(body.password.strip())
	except ValueError as e:
		return {'success': False, 'message': str(e)}

	user = User(
		username=username,
		password_hash=password_hash,
		role=role,
		is_active=True,
	)
	session.add(user)
	session.commit()
	session.refresh(user)
	return {
		'success': True,
		'user': {
			'id': user.id,
			'username': user.username,
			'role': user.role,
			'is_active': user.is_active,
		},
	}


class UpdateRoleRequest(BaseModel):
	role: str


@router.post('/users/{user_id}/role')
async def update_user_role(
	user_id: int,
	body: UpdateRoleRequest,
	current_user: User = Depends(require_admin),
	session: Session = Depends(get_session),
):
	"""修改用户角色"""
	user = session.get(User, user_id)
	if not user:
		return {'success': False, 'message': '用户不存在'}

	new_role = body.role.strip().lower()
	if new_role not in {'admin', 'user'}:
		return {'success': False, 'message': '角色必须是 admin 或 user'}

	if user.id == current_user.id and new_role != 'admin':
		return {'success': False, 'message': '不能把自己降级为普通用户'}

	user.role = new_role
	session.add(user)
	session.commit()
	return {'success': True, 'role': user.role}


class UpdateStatusRequest(BaseModel):
	is_active: bool


@router.post('/users/{user_id}/status')
async def update_user_status(
	user_id: int,
	body: UpdateStatusRequest,
	current_user: User = Depends(require_admin),
	session: Session = Depends(get_session),
):
	"""启用/禁用用户"""
	user = session.get(User, user_id)
	if not user:
		return {'success': False, 'message': '用户不存在'}
	if user.id == current_user.id and not body.is_active:
		return {'success': False, 'message': '不能禁用自己的账号'}

	user.is_active = body.is_active
	session.add(user)
	session.commit()
	return {'success': True, 'is_active': user.is_active}


class ResetPasswordRequest(BaseModel):
	new_password: str


@router.post('/users/{user_id}/password')
async def reset_user_password(
	user_id: int,
	body: ResetPasswordRequest,
	current_user: User = Depends(require_admin),
	session: Session = Depends(get_session),
):
	"""管理员重置用户密码"""
	user = session.get(User, user_id)
	if not user:
		return {'success': False, 'message': '用户不存在'}

	try:
		new_hash = hash_password(body.new_password.strip())
	except ValueError as e:
		return {'success': False, 'message': str(e)}

	user.password_hash = new_hash
	session.add(user)
	session.commit()
	return {'success': True}


class DeleteUserRequest(BaseModel):
	mode: str = 'transfer_to_admin'  # transfer_to_admin / cascade_delete
	target_admin_id: int | None = None


@router.post('/users/{user_id}/delete')
async def delete_user(
	user_id: int,
	body: DeleteUserRequest,
	current_user: User = Depends(require_admin),
	session: Session = Depends(get_session),
):
	"""删除用户（支持转移数据或级联删除）"""
	user = session.get(User, user_id)
	if not user:
		return {'success': False, 'message': '用户不存在'}
	if user.id == current_user.id:
		return {'success': False, 'message': '不能删除自己的账号'}

	mode = body.mode.strip().lower()
	if mode not in {'transfer_to_admin', 'cascade_delete'}:
		return {'success': False, 'message': '删除模式无效'}

	# 防止删掉最后一个启用中的管理员
	if user.role == 'admin' and user.is_active and _active_admin_count(session) <= 1:
		return {'success': False, 'message': '不能删除最后一个启用的管理员'}

	if mode == 'transfer_to_admin':
		target_admin_id = body.target_admin_id or current_user.id
		target_admin = session.get(User, target_admin_id)
		if not target_admin or target_admin.role != 'admin' or not target_admin.is_active:
			return {'success': False, 'message': '目标管理员不存在或未启用'}
		if target_admin.id == user.id:
			return {'success': False, 'message': '目标管理员不能是待删除账号'}

		# 1) 普通 owner 数据直接转移
		for article in session.exec(select(Article).where(Article.owner_id == user.id)).all():
			article.owner_id = target_admin.id
			session.add(article)
		for word in session.exec(select(WordBook).where(WordBook.owner_id == user.id)).all():
			word.owner_id = target_admin.id
			session.add(word)
		for bm in session.exec(select(SentenceBookmark).where(SentenceBookmark.owner_id == user.id)).all():
			bm.owner_id = target_admin.id
			session.add(bm)

		# 2) 练习日志转移时处理唯一键冲突：同 owner+article+session 需合并
		user_logs = list(session.exec(select(PracticeLog).where(PracticeLog.owner_id == user.id)).all())
		for log in user_logs:
			if not log.session_id:
				log.owner_id = target_admin.id
				session.add(log)
				continue

			existing = session.exec(
				select(PracticeLog).where(
					PracticeLog.owner_id == target_admin.id,
					PracticeLog.article_id == log.article_id,
					PracticeLog.session_id == log.session_id,
				)
			).first()
			if not existing:
				log.owner_id = target_admin.id
				session.add(log)
				continue

			if log.duration_seconds > existing.duration_seconds:
				existing.duration_seconds = log.duration_seconds
			if log.sentences_practiced > existing.sentences_practiced:
				existing.sentences_practiced = log.sentences_practiced
			session.add(existing)
			session.delete(log)

		# 3) 删除会话与用户账号
		for login_session in session.exec(select(UserSession).where(UserSession.user_id == user.id)).all():
			session.delete(login_session)
		session.delete(user)
		session.commit()
		return {
			'success': True,
			'mode': mode,
			'transfer_to_admin_id': target_admin.id,
		}

	# cascade_delete：删除用户及其全部资源，并清理无引用文件
	user_articles = list(session.exec(select(Article).where(Article.owner_id == user.id)).all())
	user_words = list(session.exec(select(WordBook).where(WordBook.owner_id == user.id)).all())
	article_ids = [a.id for a in user_articles if a.id is not None]
	audio_files = {a.audio_file for a in user_articles if a.audio_file}
	clip_files = {w.sentence_clip for w in user_words if w.sentence_clip}

	for word in user_words:
		session.delete(word)

	# 其他用户可能在该用户文章上保存过生词，保留词条但解绑文章关联
	if article_ids:
		for foreign_word in session.exec(
			select(WordBook).where(
				WordBook.owner_id != user.id,
				WordBook.article_id.in_(article_ids),
			)
		).all():
			foreign_word.article_id = None
			session.add(foreign_word)

	log_stmt = select(PracticeLog).where(PracticeLog.owner_id == user.id)
	bm_stmt = select(SentenceBookmark).where(SentenceBookmark.owner_id == user.id)
	if article_ids:
		log_stmt = select(PracticeLog).where(
			or_(
				PracticeLog.owner_id == user.id,
				PracticeLog.article_id.in_(article_ids),
			)
		)
		bm_stmt = select(SentenceBookmark).where(
			or_(
				SentenceBookmark.owner_id == user.id,
				SentenceBookmark.article_id.in_(article_ids),
			)
		)

	for log in session.exec(log_stmt).all():
		session.delete(log)
	for bm in session.exec(bm_stmt).all():
		session.delete(bm)
	for article in user_articles:
		session.delete(article)
	for login_session in session.exec(select(UserSession).where(UserSession.user_id == user.id)).all():
		session.delete(login_session)
	session.delete(user)
	session.commit()

	_cleanup_audio_files_if_unused(audio_files, session)
	_cleanup_clip_files_if_unused(clip_files, session)

	return {
		'success': True,
		'mode': mode,
		'deleted_articles': len(user_articles),
		'deleted_words': len(user_words),
	}
