"""
认证基础工具：密码哈希与校验
"""

import base64
import hashlib
import hmac
import re
import secrets

PBKDF2_ALGO = 'pbkdf2_sha256'
PBKDF2_ROUNDS = 180000


def validate_password_strength(password: str):
	"""密码强度校验"""
	if not password:
		raise ValueError('密码不能为空')
	if len(password) < 8:
		raise ValueError('密码至少 8 位')
	if len(password) > 128:
		raise ValueError('密码过长（最多 128 位）')
	if not re.search(r'[A-Za-z]', password):
		raise ValueError('密码需包含字母')
	if not re.search(r'\d', password):
		raise ValueError('密码需包含数字')


def hash_password(password: str) -> str:
	"""使用 PBKDF2-SHA256 哈希密码"""
	validate_password_strength(password)

	salt = secrets.token_hex(16)
	dk = hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'), salt.encode('utf-8'), PBKDF2_ROUNDS)
	digest = base64.b64encode(dk).decode('ascii')
	return f'{PBKDF2_ALGO}${PBKDF2_ROUNDS}${salt}${digest}'


def verify_password(password: str, password_hash: str) -> bool:
	"""校验明文密码与哈希是否匹配"""
	try:
		algo, rounds_raw, salt, digest = password_hash.split('$', 3)
		if algo != PBKDF2_ALGO:
			return False
		rounds = int(rounds_raw)
	except Exception:
		return False

	try:
		dk = hashlib.pbkdf2_hmac('sha256', password.encode('utf-8'), salt.encode('utf-8'), rounds)
		candidate = base64.b64encode(dk).decode('ascii')
		return hmac.compare_digest(candidate, digest)
	except Exception:
		return False
