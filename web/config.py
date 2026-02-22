"""
配置管理
"""

import os
from pathlib import Path

BASE_DIR = Path(__file__).parent.parent
DATA_DIR = BASE_DIR / 'data'
AUDIO_DIR = DATA_DIR / 'audio'

DATA_DIR.mkdir(exist_ok=True)
AUDIO_DIR.mkdir(exist_ok=True)

DATABASE_URL = f'sqlite:///{DATA_DIR / "shadowing.db"}'

# 外链导入域名白名单（可选，逗号分隔）
ARTICLE_SOURCE_ALLOWLIST = [d.strip().lower() for d in os.getenv('ARTICLE_SOURCE_ALLOWLIST', '').split(',') if d.strip()]
AUDIO_SOURCE_ALLOWLIST = [d.strip().lower() for d in os.getenv('AUDIO_SOURCE_ALLOWLIST', '').split(',') if d.strip()]

# 登录会话配置
SESSION_COOKIE_NAME = os.getenv('SESSION_COOKIE_NAME', 'shadowing_session').strip() or 'shadowing_session'
SESSION_TTL_HOURS = int(os.getenv('SESSION_TTL_HOURS', '168'))  # 默认 7 天
SESSION_COOKIE_SECURE = os.getenv('SESSION_COOKIE_SECURE', '0').strip().lower() in {'1', 'true', 'yes', 'on'}
SESSION_COOKIE_SAMESITE = os.getenv('SESSION_COOKIE_SAMESITE', 'lax').strip().lower() or 'lax'

# 首次启动自动初始化管理员（若 users 表为空）
INIT_ADMIN_USERNAME = os.getenv('INIT_ADMIN_USERNAME', 'admin').strip() or 'admin'
INIT_ADMIN_PASSWORD = os.getenv('INIT_ADMIN_PASSWORD', 'admin123456').strip() or 'admin123456'

# Edge TTS 默认语音
DEFAULT_VOICE = os.getenv('TTS_VOICE', 'en-US-AriaNeural')
# 备选语音列表
VOICE_OPTIONS = [
	('en-US-AriaNeural', 'Aria (US Female)'),
	('en-US-GuyNeural', 'Guy (US Male)'),
	('en-US-JennyNeural', 'Jenny (US Female)'),
	('en-GB-SoniaNeural', 'Sonia (UK Female)'),
	('en-GB-RyanNeural', 'Ryan (UK Male)'),
	('en-AU-NatashaNeural', 'Natasha (AU Female)'),
]

# 文章固定标签（value, 中文展示名）
ARTICLE_TAG_OPTIONS = [
	('news', '新闻资讯'),
	('business', '商业财经'),
	('technology', '科技互联网'),
	('science', '科学探索'),
	('culture', '文化社会'),
	('education', '教育学习'),
	('lifestyle', '生活方式'),
	('speech', '演讲访谈'),
	('podcast', '播客听力'),
	('exam', '考试训练'),
]
ARTICLE_TAG_VALUES = {value for value, _ in ARTICLE_TAG_OPTIONS}

# 免费词典 API
DICT_API_URL = 'https://api.dictionaryapi.dev/api/v2/entries/en'

HOST = os.getenv('HOST', '0.0.0.0')
PORT = int(os.getenv('PORT', '8800'))
