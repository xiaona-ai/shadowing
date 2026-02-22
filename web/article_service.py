"""
文章服务 — 抓取网页正文 / 导入文本
"""

import re
from typing import Optional
from urllib.parse import urljoin, urlparse

import httpx
from bs4 import BeautifulSoup
from readability import Document

from web.config import ARTICLE_SOURCE_ALLOWLIST
from web.security import validate_external_url


REDIRECT_STATUS = {301, 302, 303, 307, 308}
MAX_REDIRECTS = 5


def _fetch_html(url: str, headers: dict[str, str]) -> tuple[str, str]:
	"""安全拉取网页并手动跟随重定向"""
	current_url = validate_external_url(url, allowed_domains=ARTICLE_SOURCE_ALLOWLIST or None)

	with httpx.Client(timeout=30.0, follow_redirects=False, verify=True) as client:
		for _ in range(MAX_REDIRECTS + 1):
			resp = client.get(current_url, headers=headers)

			if resp.status_code in REDIRECT_STATUS:
				location = resp.headers.get('location')
				if not location:
					raise RuntimeError('重定向缺少 Location 头')
				next_url = urljoin(current_url, location)
				current_url = validate_external_url(next_url, allowed_domains=ARTICLE_SOURCE_ALLOWLIST or None)
				continue

			resp.raise_for_status()
			return resp.text, current_url

	raise RuntimeError('重定向次数过多')


def extract_article_from_url(url: str) -> Optional[dict]:
	"""从 URL 提取文章标题和正文"""
	try:
		headers = {
			'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/138.0.0.0 Safari/537.36',
			'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
			'Accept-Language': 'en-US,en;q=0.9',
		}
		print(f'[ARTICLE] Fetching {url}...')
		html, final_url = _fetch_html(url, headers)

		print(f'[ARTICLE] Got {len(html)} bytes from {final_url}')

		# 方案1: readability-lxml 提取主要内容（最可靠）
		doc = Document(html)
		title = doc.title() or ''
		content_html = doc.summary()

		# 用 BeautifulSoup 清理 readability 的输出
		soup = BeautifulSoup(content_html, 'html.parser')

		# 移除所有标签的属性，只留文本
		for tag in soup(['script', 'style', 'figure', 'img', 'video', 'audio', 'iframe', 'svg']):
			tag.decompose()

		# 提取段落
		paragraphs = soup.find_all(['p', 'li'])
		text_parts = []
		for p in paragraphs:
			text = p.get_text(strip=True)
			# 过滤噪音：分隔线、太短、纯符号
			if len(text) < 20:
				continue
			if text.startswith('_') and text.count('_') > len(text) * 0.5:
				continue
			if re.match(r'^[\W\s]+$', text):
				continue
			text_parts.append(text)

		# 方案2: 如果 readability 没提取到，fallback 到原始 HTML
		if not text_parts:
			original_soup = BeautifulSoup(html, 'html.parser')
			for tag in original_soup(['script', 'style', 'nav', 'footer', 'header', 'aside']):
				tag.decompose()

			# 尝试常见内容选择器
			main_el = None
			for sel in ['article', '[role="main"]', 'main', '.article-body', '.post-content',
						'.entry-content', '.content-body', '.widget-richtext', '.story-body',
						'.wsw', '#article-content', '.article__body']:
				main_el = original_soup.select_one(sel)
				if main_el:
					break

			if not main_el:
				main_el = original_soup.find('body') or original_soup

			paragraphs = main_el.find_all(['p', 'li'])
			for p in paragraphs:
				text = p.get_text(strip=True)
				if len(text) < 20:
					continue
				if text.startswith('_') and text.count('_') > len(text) * 0.5:
					continue
				if re.match(r'^[\W\s]+$', text):
					continue
				text_parts.append(text)

		# 方案3: 最后兜底，取所有文本
		if not text_parts:
			body_soup = BeautifulSoup(html, 'html.parser')
			for tag in body_soup(['script', 'style', 'nav', 'footer', 'header']):
				tag.decompose()
			body = body_soup.find('body')
			if body:
				raw_text = body.get_text(separator='\n', strip=True)
				lines = [l.strip() for l in raw_text.split('\n') if len(l.strip()) > 30]
				text_parts = lines[:50]  # 最多取 50 段

		if not text_parts:
			return None

		content = '\n\n'.join(text_parts)

		# 清理多余空白
		content = re.sub(r'[ \t]+', ' ', content).strip()

		if len(content) < 50:
			print(f'[ARTICLE] Content too short ({len(content)} chars), returning None')
			return None

		print(f'[ARTICLE] Extracted: {len(content)} chars, {len(text_parts)} parts')

		# 如果 readability 没给好标题，从原始 HTML 拿
		if not title or title == '[Untitled]':
			original_soup = BeautifulSoup(html, 'html.parser')
			if original_soup.title:
				title = original_soup.title.string or ''
			if not title:
				h1 = original_soup.find('h1')
				if h1:
					title = h1.get_text(strip=True)
		if not title:
			title = content[:60] + '...'

		# 判断来源
		source_name = 'Web'
		domain = urlparse(final_url).hostname.lower() if urlparse(final_url).hostname else ''
		if 'voa' in domain:
			source_name = 'VOA'
		elif 'bbc' in domain:
			source_name = 'BBC'
		elif 'ted.com' in domain:
			source_name = 'TED'
		elif 'npr' in domain:
			source_name = 'NPR'
		elif 'cnn' in domain:
			source_name = 'CNN'
		elif 'guardian' in domain:
			source_name = 'Guardian'
		elif 'nytimes' in domain:
			source_name = 'NYT'

		return {
			'title': title.strip()[:500],
			'content': content,
			'source_name': source_name,
			'word_count': len(content.split()),
		}

	except Exception as e:
		print(f'[ARTICLE] Failed to extract from {url}: {e}')
		return None


def clean_text_for_tts(text: str) -> str:
	"""清理文本，使其适合 TTS"""
	# 移除括号内容（如引用标记）
	text = re.sub(r'\[\d+\]', '', text)
	# 移除多余空白
	text = re.sub(r'\s+', ' ', text).strip()
	return text
