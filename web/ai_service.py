"""
AI 服务 — 文章导入时自动处理：翻译、难度分级、精选片段
支持分批处理长文章（每批 BATCH_SIZE 句）
"""

import asyncio
import json
import os

import httpx

AI_API_BASE = os.getenv('AI_API_BASE', 'https://api.42w.shop/v1')
AI_API_KEY = os.getenv('AI_API_KEY', '')
AI_MODEL = os.getenv('AI_MODEL', 'gpt-5.3-codex')

BATCH_SIZE = 80  # 每批最多句数
RPM_DELAY = 13   # 请求间隔秒数（RPM ≤ 5）

TRANSLATE_SYSTEM = """You are an English-to-Chinese translator for language learners. Respond ONLY with a JSON array of Chinese translations, no markdown, no explanation.

Rules:
- Output a JSON array with exactly N Chinese strings, one per input sentence
- Translations should be natural, fluent Chinese (not word-by-word)
- Keep the same order as input
- For very short/trivial sentences, still provide a translation
- Example: ["这是第一句的翻译。", "这是第二句的翻译。"]"""

ANALYZE_SYSTEM = """You are an English learning assistant. Respond ONLY with valid JSON, no markdown.

Analyze the overall difficulty and pick best sentences for shadowing practice.

JSON schema:
{
  "difficulty": "A1|A2|B1|B2|C1|C2",
  "difficulty_label": "入门|初级|中级|中高级|高级|精通",
  "recommended_indices": [0, 3, 7]
}

Rules:
- difficulty: CEFR level based on vocabulary and grammar complexity of the WHOLE article
- recommended_indices: 3-5 best sentences for shadowing (diverse grammar, useful expressions, moderate length)
- indices are 0-based, referring to the full article sentence numbers"""


async def _chat(system_prompt: str, user_prompt: str, max_tokens: int = 4000) -> str:
	"""调用 AI API"""
	if not AI_API_KEY:
		raise RuntimeError('AI_API_KEY 未配置')

	async with httpx.AsyncClient(timeout=120.0) as client:
		resp = await client.post(
			f'{AI_API_BASE}/chat/completions',
			headers={'Authorization': f'Bearer {AI_API_KEY}', 'Content-Type': 'application/json'},
			json={
				'model': AI_MODEL,
				'messages': [
					{'role': 'system', 'content': system_prompt},
					{'role': 'user', 'content': user_prompt},
				],
				'max_tokens': max_tokens,
				'temperature': 0.3,
			},
		)
		resp.raise_for_status()
		data = resp.json()
		return data['choices'][0]['message']['content'].strip()


def _parse_json(raw: str):
	"""清理 markdown 包裹并解析 JSON"""
	raw = raw.strip()
	if raw.startswith('```'):
		raw = raw.split('\n', 1)[1] if '\n' in raw else raw[3:]
		if raw.endswith('```'):
			raw = raw[:-3]
		raw = raw.strip()
	return json.loads(raw)


async def _translate_batch(texts: list[str], batch_start: int) -> list[str]:
	"""翻译一批句子"""
	numbered = '\n'.join(f'{batch_start + i + 1}. {t}' for i, t in enumerate(texts))
	user = f"Translate these {len(texts)} English sentences to Chinese:\n\n{numbered}"

	raw = await _chat(TRANSLATE_SYSTEM, user, max_tokens=max(2000, len(texts) * 100))
	translations = _parse_json(raw)

	if not isinstance(translations, list):
		raise ValueError(f"Expected list, got {type(translations)}")

	# 补齐或截断
	if len(translations) < len(texts):
		translations.extend([''] * (len(texts) - len(translations)))
	elif len(translations) > len(texts):
		translations = translations[:len(texts)]

	return translations


async def analyze_article(sentences: list[dict]) -> dict:
	"""
	分析文章：翻译每句 + 难度分级 + 精选跟读片段
	长文章自动分批翻译，RPM 限制在 5 以内。
	"""
	texts = [s['text'] for s in sentences]
	total = len(texts)

	# === 分批翻译 ===
	all_translations = []
	batches = [texts[i:i + BATCH_SIZE] for i in range(0, total, BATCH_SIZE)]
	print(f'[AI] Translating {total} sentences in {len(batches)} batch(es)...')

	for batch_idx, batch in enumerate(batches):
		batch_start = batch_idx * BATCH_SIZE
		try:
			print(f'[AI]   Batch {batch_idx + 1}/{len(batches)} ({len(batch)} sentences)...')
			translations = await _translate_batch(batch, batch_start)
			all_translations.extend(translations)
			# 非空翻译数
			ok = sum(1 for t in translations if t)
			print(f'[AI]   ✅ {ok}/{len(batch)} translated')
		except Exception as e:
			print(f'[AI]   ❌ Batch {batch_idx + 1} failed: {e}')
			all_translations.extend([''] * len(batch))

		# RPM 限制（最后一批不用等）
		if batch_idx < len(batches) - 1:
			await asyncio.sleep(RPM_DELAY)

	# === 难度分级 + 推荐片段（用采样句子，节省 token）===
	sample_size = min(30, total)
	step = max(1, total // sample_size)
	sample_texts = [texts[i] for i in range(0, total, step)][:sample_size]
	sample_numbered = '\n'.join(f'{i}. {t}' for i, t in enumerate(sample_texts))

	difficulty = 'B1'
	difficulty_label = '中级'
	recommended = list(range(min(3, total)))

	try:
		# 等 RPM
		if len(batches) > 0:
			await asyncio.sleep(RPM_DELAY)

		user = f"Article has {total} sentences. Here's a representative sample:\n\n{sample_numbered}\n\nAnalyze difficulty and pick 3-5 recommended sentence indices (0-based, from the full {total}-sentence article)."
		raw = await _chat(ANALYZE_SYSTEM, user, max_tokens=500)
		result = _parse_json(raw)

		d = result.get('difficulty', 'B1')
		labels = {'A1': '入门', 'A2': '初级', 'B1': '中级', 'B2': '中高级', 'C1': '高级', 'C2': '精通'}
		if d in labels:
			difficulty = d
			difficulty_label = labels[d]

		rec = result.get('recommended_indices', [])
		rec = [i for i in rec if isinstance(i, int) and 0 <= i < total]
		if rec:
			recommended = rec
	except Exception as e:
		print(f'[AI] Difficulty analysis failed: {e}')

	print(f'[AI] Done: {difficulty} | {sum(1 for t in all_translations if t)}/{total} translated | {len(recommended)} recommended')

	return {
		'translations': all_translations,
		'difficulty': difficulty,
		'difficulty_label': difficulty_label,
		'recommended_segments': recommended,
	}
