"""
TTS 服务 — 使用 Edge TTS 生成音频 + 句子时间戳
"""

import asyncio
import hashlib
import json
import re
from pathlib import Path

import edge_tts

from web.config import AUDIO_DIR, DEFAULT_VOICE


def split_into_sentences(text: str) -> list[str]:
	"""将文本拆分为句子"""
	# 按句号、问号、感叹号拆分，保留分隔符
	raw = re.split(r'(?<=[.!?])\s+', text.strip())
	sentences = []
	for s in raw:
		s = s.strip()
		if s:
			sentences.append(s)
	return sentences


async def generate_audio(text: str, voice: str = DEFAULT_VOICE) -> dict:
	"""
	生成音频文件并提取句子级时间戳

	Returns:
		{
			'audio_file': 'xxx.mp3',
			'sentences': [{'text': '...', 'start': 0, 'end': 1500}],
			'duration_ms': 5000
		}
	"""
	# 生成文件名（基于内容 hash）
	content_hash = hashlib.md5(f'{text}:{voice}'.encode()).hexdigest()[:12]
	audio_filename = f'{content_hash}.mp3'
	audio_path = AUDIO_DIR / audio_filename
	meta_path = AUDIO_DIR / f'{content_hash}.json'

	# 如果音频和元数据都已存在，直接返回缓存
	if audio_path.exists() and meta_path.exists():
		try:
			cached = json.loads(meta_path.read_text())
			return {
				'audio_file': audio_filename,
				'sentences': cached['sentences'],
				'duration_ms': cached['duration_ms'],
			}
		except (json.JSONDecodeError, KeyError):
			pass  # 缓存损坏，重新生成

	communicate = edge_tts.Communicate(text, voice)

	# 收集句子边界
	sentence_boundaries = []
	audio_chunks = []

	async for chunk in communicate.stream():
		if chunk['type'] == 'audio':
			audio_chunks.append(chunk['data'])
		elif chunk['type'] == 'SentenceBoundary':
			sentence_boundaries.append({
				'text': chunk['text'],
				'start': chunk['offset'] / 10000,  # 100ns -> ms
				'end': (chunk['offset'] + chunk['duration']) / 10000,
			})

	# 写入音频文件
	if audio_chunks:
		with open(audio_path, 'wb') as f:
			for chunk in audio_chunks:
				f.write(chunk)

	# 如果没有获取到 SentenceBoundary，手动拆分
	if not sentence_boundaries:
		sentences = split_into_sentences(text)
		# 均匀分配时间（粗略估计）
		total_chars = sum(len(s) for s in sentences)
		# 估算总时长：大约每个字符 80ms
		estimated_total = total_chars * 80
		current_ms = 0
		for s in sentences:
			duration = int(len(s) / total_chars * estimated_total)
			sentence_boundaries.append({
				'text': s,
				'start': current_ms,
				'end': current_ms + duration,
			})
			current_ms += duration

	# 修正时间戳重叠：确保每句的 start >= 上一句的 end
	for i in range(1, len(sentence_boundaries)):
		prev_end = sentence_boundaries[i - 1]['end']
		curr_start = sentence_boundaries[i]['start']
		if curr_start < prev_end:
			mid = (prev_end + curr_start) / 2
			sentence_boundaries[i - 1]['end'] = mid
			sentence_boundaries[i]['start'] = mid

	# 计算总时长
	duration_ms = 0
	if sentence_boundaries:
		duration_ms = int(sentence_boundaries[-1]['end'])

	# 缓存元数据
	meta_path.write_text(json.dumps({
		'sentences': sentence_boundaries,
		'duration_ms': duration_ms,
	}, ensure_ascii=False))

	return {
		'audio_file': audio_filename,
		'sentences': sentence_boundaries,
		'duration_ms': duration_ms,
	}


def generate_audio_sync(text: str, voice: str = DEFAULT_VOICE) -> dict:
	"""同步包装器"""
	return asyncio.run(generate_audio(text, voice))
