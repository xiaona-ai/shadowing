"""
数据库模型
"""

import json
from datetime import datetime
from typing import Optional

from sqlalchemy import text
from sqlmodel import Field, Session, SQLModel, create_engine, select

from web.auth_utils import hash_password
from web.config import DATABASE_URL, INIT_ADMIN_PASSWORD, INIT_ADMIN_USERNAME


class User(SQLModel, table=True):
	"""用户表"""

	__tablename__ = 'users'

	id: Optional[int] = Field(default=None, primary_key=True)
	username: str = Field(max_length=64, index=True)
	password_hash: str = Field(max_length=255)
	role: str = Field(default='user', max_length=20)  # admin / user
	is_active: bool = Field(default=True)
	created_at: datetime = Field(default_factory=datetime.now)


class UserSession(SQLModel, table=True):
	"""登录会话表"""

	__tablename__ = 'user_sessions'

	id: Optional[int] = Field(default=None, primary_key=True)
	token: str = Field(max_length=255, index=True)
	user_id: int = Field(index=True)
	expires_at: datetime
	ip: Optional[str] = Field(default=None, max_length=64)
	user_agent: Optional[str] = Field(default=None, max_length=300)
	created_at: datetime = Field(default_factory=datetime.now)


class Article(SQLModel, table=True):
	"""文章表"""

	__tablename__ = 'articles'

	id: Optional[int] = Field(default=None, primary_key=True)
	owner_id: Optional[int] = Field(default=None, index=True)
	title: str = Field(max_length=500)
	content: str  # 纯文本内容
	source_url: Optional[str] = Field(default=None, max_length=1000)
	source_name: Optional[str] = Field(default=None, max_length=100)  # VOA, BBC, TED, Custom
	voice: str = Field(default='en-US-AriaNeural', max_length=100)
	audio_file: Optional[str] = Field(default=None, max_length=500)  # 音频文件路径
	sentences_json: Optional[str] = Field(default=None)  # JSON: [{text, start, end}]
	duration_ms: Optional[int] = Field(default=None)
	word_count: int = Field(default=0)
	practice_count: int = Field(default=0)  # 练习次数
	is_favorite: bool = Field(default=False)
	difficulty: Optional[str] = Field(default=None, max_length=10)  # CEFR: A1-C2
	difficulty_label: Optional[str] = Field(default=None, max_length=20)  # 中文标签
	translations_json: Optional[str] = Field(default=None)  # JSON: ['句1翻译', '句2翻译', ...]
	recommended_json: Optional[str] = Field(default=None)  # JSON: [0, 3, 7] 推荐跟读句子索引
	tags_json: Optional[str] = Field(default=None)  # JSON: ['news', 'technology']
	created_at: datetime = Field(default_factory=datetime.now)

	def get_sentences(self) -> list[dict]:
		"""获取句子列表（含时间戳）"""
		if not self.sentences_json:
			return []
		try:
			return json.loads(self.sentences_json)
		except (json.JSONDecodeError, TypeError):
			return []

	def set_sentences(self, sentences: list[dict]):
		"""设置句子列表"""
		self.sentences_json = json.dumps(sentences, ensure_ascii=False)

	def get_tags(self) -> list[str]:
		"""获取文章标签"""
		if not self.tags_json:
			return []
		try:
			value = json.loads(self.tags_json)
			if not isinstance(value, list):
				return []
			return [str(v).strip() for v in value if str(v).strip()]
		except (json.JSONDecodeError, TypeError):
			return []

	def set_tags(self, tags: list[str]):
		"""设置文章标签"""
		self.tags_json = json.dumps(tags, ensure_ascii=False)


class WordBook(SQLModel, table=True):
	"""生词本"""

	__tablename__ = 'wordbook'

	id: Optional[int] = Field(default=None, primary_key=True)
	owner_id: Optional[int] = Field(default=None, index=True)
	word: str = Field(max_length=100, index=True)
	phonetic: Optional[str] = Field(default=None, max_length=200)
	pos: Optional[str] = Field(default=None, max_length=50)  # 主要词性: noun, verb, adjective...
	definition: Optional[str] = Field(default=None)  # JSON 格式定义
	context_sentence: Optional[str] = Field(default=None, max_length=1000)
	article_id: Optional[int] = Field(default=None)
	sentence_clip: Optional[str] = Field(default=None, max_length=500)  # 原文句子音频片段文件名
	mastered: bool = Field(default=False)
	created_at: datetime = Field(default_factory=datetime.now)


class PracticeLog(SQLModel, table=True):
	"""练习记录"""

	__tablename__ = 'practice_logs'

	id: Optional[int] = Field(default=None, primary_key=True)
	owner_id: Optional[int] = Field(default=None, index=True)
	article_id: int = Field(index=True)
	session_id: Optional[str] = Field(default=None, max_length=64, index=True)  # 前端会话 ID，用于幂等去重
	duration_seconds: int = Field(default=0)  # 练习时长
	sentences_practiced: int = Field(default=0)  # 练习了多少句
	created_at: datetime = Field(default_factory=datetime.now)


class SentenceBookmark(SQLModel, table=True):
	"""句子收藏"""

	__tablename__ = 'sentence_bookmarks'

	id: Optional[int] = Field(default=None, primary_key=True)
	owner_id: Optional[int] = Field(default=None, index=True)
	article_id: int = Field(index=True)
	sentence_idx: int
	note: Optional[str] = Field(default=None, max_length=500)
	created_at: datetime = Field(default_factory=datetime.now)


engine = create_engine(DATABASE_URL, echo=False)


def _run_migrations():
	with engine.connect() as conn:
		sql_list = [
			'ALTER TABLE wordbook ADD COLUMN pos VARCHAR(50)',
			'ALTER TABLE wordbook ADD COLUMN sentence_clip VARCHAR(500)',
			'ALTER TABLE articles ADD COLUMN difficulty VARCHAR(10)',
			'ALTER TABLE articles ADD COLUMN difficulty_label VARCHAR(20)',
			'ALTER TABLE articles ADD COLUMN translations_json TEXT',
			'ALTER TABLE articles ADD COLUMN recommended_json TEXT',
			'ALTER TABLE articles ADD COLUMN tags_json TEXT',
			'ALTER TABLE practice_logs ADD COLUMN session_id VARCHAR(64)',
			'ALTER TABLE articles ADD COLUMN owner_id INTEGER',
			'ALTER TABLE wordbook ADD COLUMN owner_id INTEGER',
			'ALTER TABLE practice_logs ADD COLUMN owner_id INTEGER',
			'ALTER TABLE sentence_bookmarks ADD COLUMN owner_id INTEGER',
		]

		for sql in sql_list:
			try:
				conn.execute(text(sql))
				conn.commit()
			except Exception:
				pass

		index_sql_list = [
			'CREATE INDEX IF NOT EXISTS ix_articles_owner_id ON articles (owner_id)',
			'CREATE INDEX IF NOT EXISTS ix_wordbook_owner_id ON wordbook (owner_id)',
			'CREATE INDEX IF NOT EXISTS ix_practice_logs_owner_id ON practice_logs (owner_id)',
			'CREATE INDEX IF NOT EXISTS ix_sentence_bookmarks_owner_id ON sentence_bookmarks (owner_id)',
			'CREATE INDEX IF NOT EXISTS ix_practice_logs_session_id ON practice_logs (session_id)',
			'CREATE INDEX IF NOT EXISTS ix_articles_source_name ON articles (source_name)',
			'CREATE INDEX IF NOT EXISTS ix_articles_difficulty ON articles (difficulty)',
			'DROP INDEX IF EXISTS ux_practice_logs_article_session',
			'CREATE UNIQUE INDEX IF NOT EXISTS ux_practice_logs_owner_article_session ON practice_logs (owner_id, article_id, session_id) WHERE session_id IS NOT NULL',
			'CREATE UNIQUE INDEX IF NOT EXISTS ux_users_username ON users (username)',
			'CREATE UNIQUE INDEX IF NOT EXISTS ux_user_sessions_token ON user_sessions (token)',
		]
		for sql in index_sql_list:
			try:
				conn.execute(text(sql))
				conn.commit()
			except Exception:
				pass


def _ensure_seed_admin():
	with Session(engine) as session:
		exists_any = session.exec(select(User.id).limit(1)).first()
		if not exists_any:
			admin = User(
				username=INIT_ADMIN_USERNAME,
				password_hash=hash_password(INIT_ADMIN_PASSWORD),
				role='admin',
				is_active=True,
			)
			session.add(admin)
			session.commit()
			session.refresh(admin)
			print(f'[AUTH] Created initial admin user: {INIT_ADMIN_USERNAME}')
			if INIT_ADMIN_PASSWORD == 'admin123456':
				print('[AUTH] WARNING: 请尽快修改默认管理员密码 admin123456')


def _backfill_owner():
	with Session(engine) as session:
		default_owner = session.exec(
			select(User).where(User.role == 'admin').order_by(User.id.asc()).limit(1)
		).first()
		if not default_owner:
			default_owner = session.exec(select(User).order_by(User.id.asc()).limit(1)).first()
		if not default_owner:
			return
		owner_id = default_owner.id

	with engine.connect() as conn:
		for table in ['articles', 'wordbook', 'practice_logs', 'sentence_bookmarks']:
			try:
				conn.execute(text(f'UPDATE {table} SET owner_id = :owner_id WHERE owner_id IS NULL'), {'owner_id': owner_id})
				conn.commit()
			except Exception:
				pass


def init_db():
	"""初始化数据库"""
	SQLModel.metadata.create_all(engine)
	_run_migrations()
	_ensure_seed_admin()
	_backfill_owner()


def get_session():
	with Session(engine) as session:
		yield session
