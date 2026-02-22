"""
认证依赖：当前用户、管理员权限、会话管理
"""

import secrets
from datetime import datetime, timedelta

from fastapi import Depends, HTTPException, Request, status
from sqlmodel import Session, select

from web.config import SESSION_COOKIE_NAME, SESSION_TTL_HOURS
from web.database import User, UserSession, get_session


def _extract_session_token(request: Request) -> str:
	return request.cookies.get(SESSION_COOKIE_NAME, '').strip()


def create_login_session(
	user_id: int,
	session: Session,
	request: Request | None = None,
) -> UserSession:
	"""创建登录会话"""
	token = secrets.token_urlsafe(32)
	expires_at = datetime.now() + timedelta(hours=SESSION_TTL_HOURS)

	user_agent = (request.headers.get('user-agent', '')[:300] if request else '')
	ip = (request.client.host if request and request.client else None)

	login_session = UserSession(
		token=token,
		user_id=user_id,
		expires_at=expires_at,
		user_agent=user_agent or None,
		ip=ip,
	)
	session.add(login_session)
	session.commit()
	session.refresh(login_session)
	return login_session


def destroy_session_by_token(token: str, session: Session):
	"""按 token 删除会话"""
	if not token:
		return
	db_session = session.exec(select(UserSession).where(UserSession.token == token)).first()
	if db_session:
		session.delete(db_session)
		session.commit()


def get_optional_user(
	request: Request,
	session: Session = Depends(get_session),
) -> User | None:
	"""获取当前登录用户（可为空）"""
	token = _extract_session_token(request)
	if not token:
		return None

	db_session = session.exec(select(UserSession).where(UserSession.token == token)).first()
	if not db_session:
		return None

	if db_session.expires_at < datetime.now():
		session.delete(db_session)
		session.commit()
		return None

	user = session.get(User, db_session.user_id)
	if not user or not user.is_active:
		return None

	return user


def get_current_user(
	current_user: User | None = Depends(get_optional_user),
) -> User:
	"""获取当前用户（必须登录）"""
	if not current_user:
		raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail='请先登录')
	return current_user


def require_admin(
	current_user: User = Depends(get_current_user),
) -> User:
	"""要求管理员权限"""
	if current_user.role != 'admin':
		raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail='需要管理员权限')
	return current_user


def ensure_article_access(current_user: User, owner_id: int | None):
	"""校验当前用户是否可访问某条 article 资源"""
	if current_user.role == 'admin':
		return
	if owner_id is None or owner_id != current_user.id:
		raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail='无权访问该资源')
