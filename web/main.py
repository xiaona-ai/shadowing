"""
FastAPI 应用入口
"""

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from web.config import AUDIO_DIR, BASE_DIR, DATA_DIR
from web.database import init_db
from web.routes import admin, articles, auth, pages, practice, sentences, words


@asynccontextmanager
async def lifespan(app: FastAPI):
	print('[APP] Initializing database...')
	init_db()
	print('[APP] Application started')
	yield
	print('[APP] Application stopped')


app = FastAPI(
	title='Shadowing',
	description='Personal English Shadow Reading Practice',
	version='0.1.0',
	lifespan=lifespan,
)

# 静态文件
app.mount('/static', StaticFiles(directory=str(BASE_DIR / 'web' / 'static')), name='static')
app.mount('/audio', StaticFiles(directory=str(AUDIO_DIR)), name='audio')
app.mount('/clips', StaticFiles(directory=str(DATA_DIR / 'word_clips')), name='clips')

# 路由
app.include_router(pages.router)
app.include_router(auth.router)
app.include_router(admin.router)
app.include_router(articles.router)
app.include_router(practice.router)
app.include_router(sentences.router)
app.include_router(words.router)
