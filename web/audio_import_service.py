"""
音频导入服务 — 从 YouTube / 播客 / TED 等下载真人音频并用 Whisper 转录
"""

import hashlib
import json
import os
import re
import subprocess
import tempfile
import threading
from pathlib import Path

from web.config import AUDIO_DIR, AUDIO_SOURCE_ALLOWLIST
from web.security import validate_external_url

# Whisper 模型（懒加载，首次使用时初始化）
_whisper_model = None
WHISPER_MODEL_SIZE = os.getenv('WHISPER_MODEL', 'base')
MAX_AUDIO_DURATION = int(os.getenv('MAX_AUDIO_DURATION', '1800'))  # 30 分钟
MAX_AUDIO_DIR_SIZE_MB = int(os.getenv('MAX_AUDIO_DIR_SIZE', '5120'))  # 5GB

# 并发控制：同时只允许 1 个导入任务
_import_lock = threading.Lock()


def _get_whisper_model():
	global _whisper_model
	if _whisper_model is None:
		from faster_whisper import WhisperModel

		print(f'[WHISPER] Loading model: {WHISPER_MODEL_SIZE}')
		_whisper_model = WhisperModel(WHISPER_MODEL_SIZE, device='cpu', compute_type='int8')
		print('[WHISPER] Model loaded')
	return _whisper_model


def download_audio(url: str) -> dict:
	"""
	用 yt-dlp 从 URL 下载音频（仅音频，不下载视频）

	Returns:
		{'audio_path': '/tmp/xxx.mp3', 'title': '...', 'source_name': '...', 'duration': 123.4}
	"""
	safe_url = validate_external_url(url, allowed_domains=AUDIO_SOURCE_ALLOWLIST or None)

	tmpdir = tempfile.mkdtemp(prefix='shadowing_')
	output_template = os.path.join(tmpdir, '%(id)s.%(ext)s')

	# 构建 yt-dlp 命令
	cmd = [
		'yt-dlp',
		'--no-playlist',
		'--extract-audio',
		'--audio-format', 'mp3',
		'--audio-quality', '96K',  # CBR 96kbps，确保精确seek
		'--output', output_template,
		'--print-json',
		'--no-warnings',
		'--quiet',
		'--retries', '3',
		'--socket-timeout', '30',
		'--concurrent-fragments', '4',
		'--remote-components', 'ejs:github',  # YouTube JS challenge solver
	]

	# YouTube cookies 支持
	cookies_path = os.path.join(os.path.dirname(os.path.dirname(__file__)), 'cookies.txt')
	if os.path.exists(cookies_path):
		cmd.extend(['--cookies', cookies_path])

	# 代理支持
	proxy = os.environ.get('https_proxy') or os.environ.get('HTTPS_PROXY')
	if proxy:
		cmd.extend(['--proxy', proxy])

	cmd.append(safe_url)

	print(f'[DOWNLOAD] Running yt-dlp for {safe_url}')
	result = subprocess.run(cmd, capture_output=True, text=True, timeout=300)

	if result.returncode != 0:
		error_msg = result.stderr.strip() or 'yt-dlp failed'
		raise RuntimeError(f'下载失败: {error_msg[:200]}')

	# 解析 JSON 输出
	info = json.loads(result.stdout.strip().split('\n')[-1])
	title = info.get('title', 'Untitled')
	duration = info.get('duration', 0)

	# 找到下载的 mp3 文件
	mp3_files = list(Path(tmpdir).glob('*.mp3'))
	if not mp3_files:
		# yt-dlp 可能输出了其他格式，用 ffmpeg 转换
		audio_files = list(Path(tmpdir).iterdir())
		if audio_files:
			mp3_path = os.path.join(tmpdir, 'audio.mp3')
			subprocess.run(
				['ffmpeg', '-i', str(audio_files[0]), '-vn', '-acodec', 'libmp3lame', '-q:a', '4', mp3_path],
				capture_output=True,
				timeout=120,
			)
			mp3_files = [Path(mp3_path)]

	if not mp3_files:
		raise RuntimeError('下载完成但未找到音频文件')

	# 确保 MP3 有精确 seek table（CBR + Xing header）
	raw_mp3 = str(mp3_files[0])
	fixed_mp3 = raw_mp3 + '.fixed.mp3'
	fix_result = subprocess.run(
		['ffmpeg', '-y', '-i', raw_mp3, '-c:a', 'libmp3lame', '-b:a', '96k', '-write_xing', '1', fixed_mp3],
		capture_output=True, timeout=120,
	)
	if fix_result.returncode == 0 and os.path.exists(fixed_mp3):
		os.replace(fixed_mp3, raw_mp3)
		print(f'[DOWNLOAD] MP3 re-encoded with Xing header for precise seeking')

	# 判断来源
	source_name = 'Audio'
	webpage_url = info.get('webpage_url', safe_url).lower()
	extractor = info.get('extractor', '').lower()
	if 'youtube' in extractor or 'youtube' in webpage_url:
		source_name = 'YouTube'
	elif 'ted' in extractor or 'ted.com' in webpage_url:
		source_name = 'TED'
	elif 'podcast' in extractor or 'spotify' in webpage_url:
		source_name = 'Podcast'
	elif 'bilibili' in extractor:
		source_name = 'Bilibili'
	elif 'soundcloud' in webpage_url:
		source_name = 'SoundCloud'

	return {
		'audio_path': str(mp3_files[0]),
		'title': title[:500],
		'source_name': source_name,
		'duration': duration,
		'tmpdir': tmpdir,
	}


def transcribe_audio(audio_path: str) -> dict:
	"""
	用 faster-whisper 转录音频，获取句子级时间戳

	Returns:
		{
			'text': '完整文本',
			'sentences': [{'text': '...', 'start': 0.0, 'end': 1.5}],
			'word_count': 123,
		}
	"""
	model = _get_whisper_model()

	print(f'[WHISPER] Transcribing {audio_path}')
	segments, info = model.transcribe(
		audio_path,
		language='en',
		beam_size=5,
		word_timestamps=True,
		vad_filter=True,  # 过滤静音
		vad_parameters=dict(
			min_silence_duration_ms=300,
		),
	)

	# 收集 segments（这是 generator，需遍历）
	all_segments = []
	for seg in segments:
		# 提取逐词时间戳
		words_data = []
		if seg.words:
			for w in seg.words:
				words_data.append({
					'text': w.word.strip(),
					'start': round(w.start * 1000),
					'end': round(w.end * 1000),
				})
		seg_item = {
			'text': seg.text.strip(),
			'start': round(seg.start * 1000),  # 秒 → 毫秒
			'end': round(seg.end * 1000),
		}
		if words_data:
			seg_item['words'] = words_data
		all_segments.append(seg_item)

	if not all_segments:
		raise RuntimeError('转录失败：未检测到语音内容')

	# 合并过短的 segments（<2 秒且 <5 词的合并到前一个）
	merged = [all_segments[0]]
	for seg in all_segments[1:]:
		prev = merged[-1]
		prev_words = len(prev['text'].split())
		seg_duration = seg['end'] - seg['start']
		if seg_duration < 2000 and len(seg['text'].split()) < 5 and prev_words < 20:
			prev['text'] = prev['text'] + ' ' + seg['text']
			prev['end'] = seg['end']
			# 合并 words 数组
			if 'words' in prev and 'words' in seg:
				prev['words'].extend(seg['words'])
			elif 'words' in seg:
				prev['words'] = seg['words']
		else:
			merged.append(seg)

	full_text = ' '.join(s['text'] for s in merged)
	word_count = len(full_text.split())

	print(f'[WHISPER] Done: {len(merged)} sentences, {word_count} words')

	return {
		'text': full_text,
		'sentences': merged,
		'word_count': word_count,
	}


def import_audio_url(url: str) -> dict:
	"""
	完整流程：下载音频 → 转录 → 保存到 AUDIO_DIR
	"""
	import shutil

	# 并发控制
	if not _import_lock.acquire(blocking=False):
		raise RuntimeError('有其他导入任务进行中，请稍后再试')

	try:
		# 检查磁盘空间
		audio_size_mb = sum(f.stat().st_size for f in AUDIO_DIR.iterdir() if f.is_file()) / 1024 / 1024
		if audio_size_mb > MAX_AUDIO_DIR_SIZE_MB:
			raise RuntimeError(f'音频目录已达 {audio_size_mb:.0f}MB，超过上限 {MAX_AUDIO_DIR_SIZE_MB}MB，请清理旧文章')

		# Step 1: 下载
		download_result = download_audio(url)

		try:
			# 检查时长
			if download_result['duration'] and download_result['duration'] > MAX_AUDIO_DURATION:
				raise RuntimeError(f'音频时长 {download_result["duration"]//60} 分钟，超过上限 {MAX_AUDIO_DURATION//60} 分钟')

			# Step 2: 转录
			transcribe_result = transcribe_audio(download_result['audio_path'])

			# Step 3: 复制音频到项目目录
			content_hash = hashlib.md5(f'{url}:{download_result["title"]}'.encode()).hexdigest()[:12]
			audio_filename = f'{content_hash}.mp3'
			dest_path = AUDIO_DIR / audio_filename
			shutil.copy2(download_result['audio_path'], dest_path)

			# 缓存元数据
			meta_path = AUDIO_DIR / f'{content_hash}.json'
			meta_path.write_text(json.dumps({
				'sentences': transcribe_result['sentences'],
				'duration_ms': transcribe_result['sentences'][-1]['end'] if transcribe_result['sentences'] else 0,
			}, ensure_ascii=False))

			duration_ms = transcribe_result['sentences'][-1]['end'] if transcribe_result['sentences'] else 0

			return {
				'audio_file': audio_filename,
				'title': download_result['title'],
				'content': transcribe_result['text'],
				'source_name': download_result['source_name'],
				'sentences': transcribe_result['sentences'],
				'duration_ms': duration_ms,
				'word_count': transcribe_result['word_count'],
			}
		finally:
			# 清理临时目录
			shutil.rmtree(download_result['tmpdir'], ignore_errors=True)
	finally:
		_import_lock.release()
