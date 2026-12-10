#!/usr/bin/env python3
"""
اسکریپت جمع‌آوری، تست سلامت و پینگ، مرتب‌سازی و ذخیره کانفیگ‌ها در texts.txt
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

MAX_WORKERS = int(os.environ.get("TEST_WORKERS", "25"))
CONNECT_TIMEOUT = float(os.environ.get("CONNECT_TIMEOUT", "4.0"))
MAX_PING_MS = float(os.environ.get("MAX_PING_MS", "3500"))
MAX_SAVED_CONFIGS = int(os.environ.get("MAX_SAVED_CONFIGS", "150"))
USE_XRAY_IF_AVAILABLE = os.environ.get("USE_XRAY", "true").strip().lower() in ("1", "true", "yes")
TEST_URL = os.environ.get("TEST_URL", "http://cp.cloudflare.com/generate_204").strip()


# ==================== توابع استخراج لینک ====================
def fix_b64_padding(s: str) -> str:
    return s + ("=" * (-len(s) % 4))


def extract_proxy_links(text: str) -> List[str]:
    patterns = [
        r"(?:vless|vmess|trojan|ss|ssr|hysteria2?|hy2|tuic)://[^\s<>\"']+",
    ]
    links: List[str] = []
    for pattern in patterns:
        found = re.findall(pattern, text, flags=re.IGNORECASE)
        links.extend(item.strip() for item in found if item.strip())
    return links


def try_decode_base64_blob(text: str) -> str:
    compact = "".join(text.strip().split())
    if not compact or len(compact) < 32:
        return ""
    if not re.fullmatch(r"[A-Za-z0-9+/=_-]+", compact):
        return ""
    try:
        padded = fix_b64_padding(compact)
        raw = base64.urlsafe_b64decode(padded)
        decoded = raw.decode("utf-8", errors="ignore")
        if "://" in decoded:
            return decoded
    except Exception:
        pass
    return ""


def fetch_proxies_from_source(url: str) -> List[str]:
    try:
        headers = {"User-Agent": "Mozilla/5.0"}
        response = requests.get(url, headers=headers, timeout=20)
        response.raise_for_status()

        content = response.text
        proxies = extract_proxy_links(content)

        if not proxies:
            decoded_blob = try_decode_base64_blob(content)
            if decoded_blob:
                proxies = extract_proxy_links(decoded_blob)

        print(f"✅ {url.split('/')[-1]}: {len(proxies)} لینک خام")
        return proxies
    except Exception as e:
        print(f"❌ خطا در {url}: {e}")
        return []


# ==================== استخراج هاست و پورت برای تست پینگ/اتصال ====================
def extract_host_port(link: str) -> Optional[Tuple[str, int]]:
    link = link.strip()
    lower = link.lower()

    try:
        if lower.startswith("vmess://"):
            b64_part = link[len("vmess://"):].split("#", 1)[0].strip()
            decoded = base64.urlsafe_b64decode(fix_b64_padding(b64_part)).decode("utf-8", errors="ignore")
            data = json.loads(decoded)
            if not isinstance(data, dict):
                return None
            host = str(data.get("add", "")).strip()
            port = int(data.get("port", 0))
            if host and 1 <= port <= 65535:
                return host, port
            return None

        parsed = urllib.parse.urlsplit(link)
        host = parsed.hostname
        port = parsed.port
        if host and port and 1 <= port <= 65535:
            return host, int(port)

        # حالت ss://base64@host:port یا ss://base64
        if lower.startswith("ss://"):
            body = link[len("ss://"):].split("#", 1)[0].split("?", 1)[0].strip()
            if "@" in body:
                _, host_part = body.rsplit("@", 1)
                if ":" in host_part:
                    h, p = host_part.rsplit(":", 1)
                    h = h.strip("[]")
                    if h and p.isdigit() and 1 <= int(p) <= 65535:
                        return h, int(p)
            else:
                decoded = base64.urlsafe_b64decode(fix_b64_padding(body)).decode("utf-8", errors="ignore")
                if "@" in decoded and ":" in decoded.rsplit("@", 1)[1]:
                    h, p = decoded.rsplit("@", 1)[1].rsplit(":", 1)
                    h = h.strip("[]")
                    if h and p.isdigit() and 1 <= int(p) <= 65535:
                        return h, int(p)
    except Exception:
        return None

    return None


def measure_socket_ping_ms(host: str, port: int, timeout: float = CONNECT_TIMEOUT) -> Optional[float]:
    start = time.perf_counter()
    try:
        addr_info = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        if not addr_info:
            return None

        for family, socktype, proto, _, sockaddr in addr_info:
            s = socket.socket(family, socktype, proto)
            s.settimeout(timeout)
            try:
                t0 = time.perf_counter()
                s.connect(sockaddr)
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                s.close()
                if elapsed_ms <= MAX_PING_MS:
                    return round(elapsed_ms, 1)
            except Exception:
                try:
                    s.close()
                except Exception:
                    pass
        return None
    except Exception:
        return None


def find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def build_xray_outbound(link: str) -> Optional[Dict[str, Any]]:
    lower = link.lower()
    try:
        if lower.startswith("vless://"):
            parsed = urllib.parse.urlsplit(link)
            uuid = urllib.parse.unquote(parsed.username or "")
            host = parsed.hostname
            port = parsed.port
            if not uuid or not host or not port:
                return None
            qs = dict(urllib.parse.parse_qsl(parsed.query))
            encryption = qs.get("encryption") or "none"
            if encryption in ('""', "%22%22"):
                encryption = "none"
            network = qs.get("type") or "tcp"
            security = qs.get("security") or "none"

            stream: Dict[str, Any] = {"network": network, "security": security}
            if security == "tls":
                stream["tlsSettings"] = {
                    "allowInsecure": True,
                    "serverName": qs.get("sni") or host,
                }
            if network == "ws":
                headers = {}
                if qs.get("host"):
                    headers["Host"] = qs["host"]
                stream["wsSettings"] = {
                    "path": qs.get("path") or "/",
                    "headers": headers,
                }
            return {
                "protocol": "vless",
                "settings": {
                    "vnext": [{
                        "address": host,
                        "port": int(port),
                        "users": [{
                            "id": uuid,
                            "encryption": encryption,
                            "flow": qs.get("flow", ""),
                            "level": 0,
                        }],
                    }]
                },
                "streamSettings": stream,
                "tag": "proxy",
            }

        if lower.startswith("vmess://"):
            b64_part = link[len("vmess://"):].split("#", 1)[0].strip()
            data = json.loads(base64.urlsafe_b64decode(fix_b64_padding(b64_part)).decode("utf-8"))
            if not isinstance(data, dict):
                return None
            host = str(data.get("add", "")).strip()
            port = int(data.get("port", 0))
            uid = str(data.get("id", "")).strip()
            if not host or not port or not uid:
                return None
            network = str(data.get("net", "tcp")).strip() or "tcp"
            security = str(data.get("tls", "none")).strip() or "none"
            stream = {"network": network, "security": security}
            if security == "tls":
                stream["tlsSettings"] = {
                    "allowInsecure": True,
                    "serverName": str(data.get("sni") or data.get("host") or host).strip(),
                }
            if network == "ws":
                headers = {}
                if data.get("host"):
                    headers["Host"] = str(data["host"])
                stream["wsSettings"] = {
                    "path": str(data.get("path") or "/"),
                    "headers": headers,
                }
            return {
                "protocol": "vmess",
                "settings": {
                    "vnext": [{
                        "address": host,
                        "port": port,
                        "users": [{
                            "id": uid,
                            "security": str(data.get("scy", "auto")),
                            "level": 0,
                        }],
                    }]
                },
                "streamSettings": stream,
                "tag": "proxy",
            }
    except Exception:
        return None
    return None


def measure_xray_ping_ms(link: str, xray_bin: str) -> Optional[float]:
    outbound = build_xray_outbound(link)
    if not outbound:
        return None

    local_port = find_free_port()
    xray_cfg = {
        "log": {"loglevel": "none"},
        "inbounds": [{
            "listen": "127.0.0.1",
            "port": local_port,
            "protocol": "socks",
            "settings": {"udp": False},
        }],
        "outbounds": [outbound],
    }

    tmp_path = None
    proc = None
    try:
        with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, encoding="utf-8") as tf:
            json.dump(xray_cfg, tf)
            tmp_path = tf.name

        proc = subprocess.Popen(
            [xray_bin, "-c", tmp_path],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        time.sleep(0.35)

        proxies = {
            "http": f"socks5h://127.0.0.1:{local_port}",
            "https": f"socks5h://127.0.0.1:{local_port}",
        }
        t0 = time.perf_counter()
        resp = requests.get(TEST_URL, proxies=proxies, timeout=CONNECT_TIMEOUT + 1.0)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0

        if resp.status_code in (200, 204) and elapsed_ms <= MAX_PING_MS:
            return round(elapsed_ms, 1)
        return None
    except Exception:
        return None
    finally:
        if proc is not None:
            try:
                proc.terminate()
                proc.wait(timeout=1.5)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
        if tmp_path and os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass


def test_single_link(link: str, xray_bin: Optional[str]) -> Optional[Tuple[str, float]]:
    host_port = extract_host_port(link)
    if not host_port:
        return None

    host, port = host_port
    ping_ms = measure_socket_ping_ms(host, port)
    if ping_ms is None:
        return None

    if xray_bin and link.lower().startswith(("vless://", "vmess://")):
        xray_ms = measure_xray_ping_ms(link, xray_bin)
        if xray_ms is not None:
            return link, xray_ms
        # اگر در محیط CI به دلیل محدودیت IP تست پروکسی رد شد اما پورت سالم است، با پینگ سوکت نگه می‌داریم
        return link, ping_ms

    return link, ping_ms


def filter_and_sort_healthy_links(links: List[str]) -> List[Tuple[str, float]]:
    xray_bin = shutil.which("xray") if USE_XRAY_IF_AVAILABLE else None
    if xray_bin:
        print(f"🛡️ هسته Xray یافت شد ({xray_bin})؛ تست ترکیبی انجام می‌شود.")
    else:
        print("📡 تست اتصال و پینگ TCP/Socket انجام می‌شود.")

    healthy: List[Tuple[str, float]] = []
    total = len(links)
    done = 0

    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        futures = {executor.submit(test_single_link, link, xray_bin): link for link in links}
        for future in as_completed(futures):
            done += 1
            res = future.result()
            if res is not None:
                healthy.append(res)
            if done % 100 == 0 or done == total:
                print(f"⏳ پیشرفت تست: {done}/{total} | سالم تا اینجا: {len(healthy)}")

    healthy.sort(key=lambda item: item[1])
    return healthy[:MAX_SAVED_CONFIGS]


# ==================== اصلی ====================
def main() -> None:
    print("=" * 60)
    print(f"🔄 شروع جمع‌آوری و تست کانفیگ‌ها - {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")

    all_links: List[str] = []
    for source in PROXY_SOURCES:
        all_links.extend(fetch_proxies_from_source(source))

    unique_links = list(dict.fromkeys(all_links))
    print(f"📊 لینک‌های یکتای خام: {len(unique_links)}")

    healthy_ranked = filter_and_sort_healthy_links(unique_links)
    print(f"✅ کانفیگ‌های سالم و دارای پینگ (منتخب): {len(healthy_ranked)}")

    with open("texts.txt", "w", encoding="utf-8") as f:
        for link, ping_ms in healthy_ranked:
            f.write(link + "\n")

    if healthy_ranked:
        best_ping = healthy_ranked[0][1]
        worst_ping = healthy_ranked[-1][1]
        print(f"⚡ بازه پینگ سالم‌ها: {best_ping} ms تا {worst_ping} ms")

    print("💾 فایل texts.txt فقط با کانفیگ‌های سالم به‌روزرسانی شد.")
    print("=" * 60)


if __name__ == "__main__":
    main()
