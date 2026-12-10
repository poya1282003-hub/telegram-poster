#!/usr/bin/env python3
"""
اسکریپت سه‌مرحله‌ای جمع‌آوری، اعتبارسنجی ساختار، تست واقعی با Xray و ذخیره کانفیگ‌ها در texts.txt
"""

import os
import re
import json
import time
import base64
import socket
import shutil
import subprocess
import tempfile
import urllib.parse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from typing import List, Dict, Any, Optional, Tuple

import requests

# ==================== تنظیمات ====================
PROXY_SOURCES = [
    "https://raw.githubusercontent.com/mahdibland/ShadowsocksAggregator/master/sub/sub_merge.txt",
    "https://raw.githubusercontent.com/freefq/free/master/v2",
    "https://raw.githubusercontent.com/ermaozi/get_subscribe/main/subscribe/v2ray.txt",
    "https://raw.githubusercontent.com/aiboboxx/v2rayfree/main/v2",
    "https://raw.githubusercontent.com/Pawdroid/Free-servers/main/sub",
]

OUTPUT_FILE = os.environ.get("OUTPUT_FILE", "texts.txt").strip()
MAX_WORKERS = int(os.environ.get("TEST_WORKERS", "30"))
CONNECT_TIMEOUT = float(os.environ.get("CONNECT_TIMEOUT", "3.5"))
MAX_PING_MS = float(os.environ.get("MAX_PING_MS", "3500"))
MAX_SAVED_CONFIGS = int(os.environ.get("MAX_SAVED_CONFIGS", "150"))
USE_XRAY_IF_AVAILABLE = os.environ.get("USE_XRAY", "true").strip().lower() in ("1", "true", "yes")
STRICT_XRAY_CHECK = os.environ.get("STRICT_XRAY", "true").strip().lower() in ("1", "true", "yes")
TEST_URL = os.environ.get("TEST_URL", "http://cp.cloudflare.com/generate_204").strip()

SUPPORTED_SCHEMES = (
    "vless://",
    "vmess://",
    "trojan://",
    "ss://",
    "ssr://",
    "hysteria://",
    "hysteria2://",
    "hy2://",
    "tuic://",
    "wireguard://",
)


# ==================== ابزارهای کمکی ====================
def fix_b64_padding(s: str) -> str:
    s = s.strip()
    return s + ("=" * (-len(s) % 4))


def is_valid_port(port: Any) -> bool:
    try:
        p = int(port)
        return 1 <= p <= 65535
    except (TypeError, ValueError):
        return False


def is_valid_host(host: Optional[str]) -> bool:
    if not host:
        return False
    h = host.strip().strip("[]")
    if not h or len(h) > 253 or any(ch.isspace() for ch in h):
        return False
    return True


def find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


# ==================== مرحله ۱: دریافت و اعتبارسنجی ساختار ====================
def extract_raw_links(text: str) -> List[str]:
    pattern = r"(?:vless|vmess|trojan|ss|ssr|hysteria2?|hy2|tuic|wireguard)://[^\s<>\"']+"
    matches = re.findall(pattern, text, flags=re.IGNORECASE)
    return [m.strip() for m in matches if m.strip()]


def try_decode_base64_blob(text: str) -> str:
    compact = "".join(text.strip().split())
    if not compact or len(compact) < 32:
        return ""
    if not re.fullmatch(r"[A-Za-z0-9+/=_-]+", compact):
        return ""
    try:
        raw = base64.urlsafe_b64decode(fix_b64_padding(compact))
        decoded = raw.decode("utf-8", errors="ignore")
        if "://" in decoded:
            return decoded
    except Exception:
        pass
    return ""


def fetch_proxies_from_source(url):
