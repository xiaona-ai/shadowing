"""
登录认证 API
"""

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlmodel import Session, select

from web.auth import create_login_session, destroy_session_by_token, get_current_user, get_optional_user
from web.auth_utils import hash_password, verify_password
from web.config import SESSION_COOKIE_NAME, SESSION_COOKIE_SAMESITE, SESSION_COOKIE_SECURE, SESSION_TTL_HOURS
from web.database import User, get_session

router = APIRouter(prefix='/api/auth', tags=['auth'])


def _serialize_user(user: User) -> dict:
	return {
		'id': user.id,
		'username': user.username,
		'role': user.role,
		'is_active': user.is_active,
	}


class LoginRequest(BaseModel):
	username: str
	password: str


@router.post('/login')
async def login(body: LoginRequest, request: Request, session: Session = Depends(get_session)):
	"""账号密码登录"""
	username = body.username.strip().lower()
	password = body.password
	if not username or not password:
		return {'success': False, 'message': '请输入用户名和密码'}

	user = session.exec(select(User).where(User.username == username)).first()
	if not user or not verify_password(password, user.password_hash):
		return {'success': False, 'message': '用户名或密码错误'}
	if not user.is_active:
		return {'success': False, 'message': '账号已被禁用，请联系管理员'}

	login_session = create_login_session(user.id, session, request=request)

	resp = JSONResponse({'success': True, 'user': _serialize_user(user)})
	resp.set_cookie(
		key=SESSION_COOKIE_NAME,
		value=login_session.token,
		httponly=True,
		secure=SESSION_COOKIE_SECURE,
		samesite=SESSION_COOKIE_SAMESITE,
		max_age=SESSION_TTL_HOURS * 3600,
		path='/',
	)
	return resp


@router.post('/logout')
async def logout(request: Request, session: Session = Depends(get_session)):
	"""退出登录"""
	token = request.cookies.get(SESSION_COOKIE_NAME, '').strip()
	destroy_session_by_token(token, session)

	resp = JSONResponse({'success': True})
	resp.delete_cookie(
		SESSION_COOKIE_NAME,
		path='/',
		secure=SESSION_COOKIE_SECURE,
		httponly=True,
		samesite=SESSION_COOKIE_SAMESITE,
	)
	return resp


@router.get('/me')
async def me(current_user: User = Depends(get_current_user)):
	"""获取当前登录用户"""
	return {'success': True, 'user': _serialize_user(current_user)}


class ChangePasswordRequest(BaseModel):
	old_password: str
	new_password: str


@router.post('/change-password')
async def change_password(
	body: ChangePasswordRequest,
	current_user: User = Depends(get_current_user),
	session: Session = Depends(get_session),
):
	"""修改当前用户密码"""
	if not verify_password(body.old_password, current_user.password_hash):
		return {'success': False, 'message': '旧密码错误'}
	try:
		new_hash = hash_password(body.new_password.strip())
	except ValueError as e:
		return {'success': False, 'message': str(e)}

	current_user.password_hash = new_hash
	session.add(current_user)
	session.commit()
	return {'success': True}


@router.get('/optional-me')
async def optional_me(current_user: User | None = Depends(get_optional_user)):
	"""获取当前用户（未登录不报错）"""
	if not current_user:
		return {'success': False}
	return {'success': True, 'user': _serialize_user(current_user)}
