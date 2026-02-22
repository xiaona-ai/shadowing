"""
安全相关工具：API 鉴权、外链 URL 校验
"""

import ipaddress
import socket
from urllib.parse import urlparse

from fastapi import Request


def get_request_token(request: Request) -> str:
	"""从请求中提取 API token（支持 Bearer / X-API-Token）"""
	auth_header = request.headers.get('Authorization', '').strip()
	if auth_header.lower().startswith('bearer '):
		return auth_header[7:].strip()

	header_token = request.headers.get('X-API-Token', '').strip()
	if header_token:
		return header_token

	cookie_token = request.cookies.get('api_token', '').strip()
	if cookie_token:
		return cookie_token

	return ''


def is_local_request(request: Request) -> bool:
	"""判断请求是否来自本机回环地址"""
	client = request.client
	if not client or not client.host:
		return False

	host = client.host.strip().lower()
	if host == 'localhost':
		return True

	# 兼容 IPv6 zone id（如 fe80::1%eth0）
	host = host.split('%', 1)[0]
	try:
		ip = ipaddress.ip_address(host)
		if ip.is_loopback:
			return True
		if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
			return ip.ipv4_mapped.is_loopback
		return False
	except ValueError:
		return False


def validate_external_url(url: str, allowed_domains: list[str] | None = None) -> str:
	"""
	校验外链 URL，防止 SSRF / 内网探测

	Returns:
		规范化后的 URL（去除两端空白）
	"""
	clean = (url or '').strip()
	if not clean:
		raise ValueError('URL 不能为空')

	parsed = urlparse(clean)
	if parsed.scheme not in {'http', 'https'}:
		raise ValueError('仅支持 http/https URL')
	if not parsed.hostname:
		raise ValueError('URL 缺少主机名')
	if parsed.username or parsed.password:
		raise ValueError('URL 不允许包含用户名或密码')

	host = parsed.hostname.strip().lower()
	if host in {'localhost', 'localhost.localdomain'}:
		raise ValueError('禁止访问本机地址')

	# 可选域名白名单（支持精确匹配和后缀匹配）
	if allowed_domains:
		matched = any(host == d or host.endswith(f'.{d}') for d in allowed_domains)
		if not matched:
			raise ValueError('URL 域名不在允许范围内')

	# DNS 解析后校验全部 IP，避免通过域名访问私网
	try:
		default_port = 443 if parsed.scheme == 'https' else 80
		addrinfos = socket.getaddrinfo(host, parsed.port or default_port, proto=socket.IPPROTO_TCP)
	except socket.gaierror as e:
		raise ValueError(f'无法解析域名: {host}') from e

	checked = False
	for info in addrinfos:
		ip_str = info[4][0]
		try:
			ip = ipaddress.ip_address(ip_str)
		except ValueError:
			continue
		checked = True
		# Note: skip is_reserved for IPv6 — Python marks some valid
		# global unicast addresses (e.g. 2001::) as reserved incorrectly
		is_bad = (
			ip.is_private
			or ip.is_loopback
			or ip.is_link_local
			or ip.is_multicast
			or ip.is_unspecified
		)
		if not is_bad and ip.version == 4:
			is_bad = ip.is_reserved
		if is_bad:
			raise ValueError(f'禁止访问内网或保留地址: {ip}')

	if not checked:
		raise ValueError('URL 地址解析失败')

	return clean
