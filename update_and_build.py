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


def fetch_proxies_from_source(url: str) -> List[str]:
    try:
        headers = {"User-Agent": "Mozilla/5.0"}
        response = requests.get(url, headers=headers, timeout=20)
        response.raise_for_status()

        content = response.text
        links = extract_raw_links(content)
        if not links:
            decoded_blob = try_decode_base64_blob(content)
            if decoded_blob:
                links = extract_raw_links(decoded_blob)

        print(f"✅ {url.split('/')[-1]}: {len(links)} لینک خام")
        return links
    except Exception as e:
        print(f"❌ خطا در دریافت از {url}: {e}")
        return []


def validate_and_extract_endpoint(link: str) -> Optional[Tuple[str, int]]:
    cleaned = link.strip()
    if not cleaned:
        return None

    lower = cleaned.lower()
    if not lower.startswith(SUPPORTED_SCHEMES):
        return None

    try:
        if lower.startswith("vmess://"):
            b64_part = cleaned[len("vmess://"):].split("#", 1)[0].strip()
            if not b64_part:
                return None
            decoded_str = base64.urlsafe_b64decode(fix_b64_padding(b64_part)).decode("utf-8")
            data = json.loads(decoded_str)
            if not isinstance(data, dict):
                return None

            host = str(data.get("add", "")).strip()
            port = data.get("port")
            user_id = str(data.get("id", "")).strip()
            if not user_id or not is_valid_host(host) or not is_valid_port(port):
                return None
            return host.strip("[]"), int(port)

        if lower.startswith("vless://"):
            parsed = urllib.parse.urlsplit(cleaned)
            uuid = urllib.parse.unquote(parsed.username or "").strip()
            if not uuid or not is_valid_host(parsed.hostname) or not is_valid_port(parsed.port):
                return None
            return parsed.hostname.strip("[]"), int(parsed.port)

        if lower.startswith("ss://"):
            body = cleaned[len("ss://"):].split("#", 1)[0].split("?", 1)[0].strip()
            if not body:
                return None

            if "@" in body:
                user_part, host_part = body.rsplit("@", 1)
                if not user_part or ":" not in host_part:
                    return None
                host, port_str = host_part.rsplit(":", 1)
                if not is_valid_host(host) or not is_valid_port(port_str):
                    return None
                return host.strip("[]"), int(port_str)
            else:
                decoded = base64.urlsafe_b64decode(fix_b64_padding(body)).decode("utf-8", errors="ignore")
                if "@" not in decoded:
                    return None
                _, host_part = decoded.rsplit("@", 1)
                if ":" not in host_part:
                    return None
                host, port_str = host_part.rsplit(":", 1)
                if not is_valid_host(host) or not is_valid_port(port_str):
                    return None
                return host.strip("[]"), int(port_str)

        parsed = urllib.parse.urlsplit(cleaned)
        if not is_valid_host(parsed.hostname) or not is_valid_port(parsed.port):
            return None
        return parsed.hostname.strip("[]"), int(parsed.port)

    except Exception:
        return None


def filter_valid_structure(links: List[str]) -> List[Tuple[str, str, int]]:
    valid: List[Tuple[str, str, int]] = []
    for link in links:
        endpoint = validate_and_extract_endpoint(link)
        if endpoint is not None:
            host, port = endpoint
            valid.append((link, host, port))
    return valid


# ==================== مرحله ۲: تست اتصال و پینگ ====================
def measure_socket_ping_ms(host: str, port: int, timeout: float = CONNECT_TIMEOUT) -> Optional[float]:
    try:
        addr_info = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
        if not addr_info:
            return None

        best_ms: Optional[float] = None
        for family, socktype, proto, _, sockaddr in addr_info:
            sock = socket.socket(family, socktype, proto)
            sock.settimeout(timeout)
            try:
                t0 = time.perf_counter()
                sock.connect(sockaddr)
                elapsed_ms = (time.perf_counter() - t0) * 1000.0
                if elapsed_ms <= MAX_PING_MS:
                    if best_ms is None or elapsed_ms < best_ms:
                        best_ms = elapsed_ms
            except Exception:
                pass
            finally:
                try:
                    sock.close()
                except Exception:
                    pass

        return round(best_ms, 1) if best_ms is not None else None
    except Exception:
        return None


def build_xray_outbound(link: str) -> Optional[Dict[str, Any]]:
    lower = link.lower()
    try:
        parsed = urllib.parse.urlsplit(link)
        qs = dict(urllib.parse.parse_qsl(parsed.query))

        if lower.startswith("vless://"):
            uuid = urllib.parse.unquote(parsed.username or "").strip()
            host = (parsed.hostname or "").strip("[]")
            port = int(parsed.port or 0)
            if not uuid or not host or not is_valid_port(port):
                return None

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
            elif security == "reality":
                stream["realitySettings"] = {
                    "serverName": qs.get("sni") or host,
                    "fingerprint": qs.get("fp") or "chrome",
                    "publicKey": qs.get("pbk") or "",
                    "shortId": qs.get("sid") or "",
                    "spiderX": qs.get("spx") or "/",
                }

            if network == "ws":
                headers: Dict[str, str] = {}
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
                        "port": port,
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

            host = str(data.get("add", "")).strip().strip("[]")
            port = int(data.get("port", 0))
            uid = str(data.get("id", "")).strip()
            if not host or not uid or not is_valid_port(port):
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

        if lower.startswith("trojan://"):
            password = urllib.parse.unquote(parsed.username or "").strip()
            host = (parsed.hostname or "").strip("[]")
            port = int(parsed.port or 0)
            if not password or not host or not is_valid_port(port):
                return None

            network = qs.get("type") or "tcp"
            security = qs.get("security") or "tls"
            stream = {"network": network, "security": security}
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
                "protocol": "trojan",
                "settings": {
                    "servers": [{
                        "address": host,
                        "port": port,
                        "password": password,
                        "level": 0,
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
        time.sleep(0.3)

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


def probe_link(item: Tuple[str, str, int], xray_bin: Optional[str]) -> Optional[Tuple[str, float]]:
    link, host, port = item

    socket_ms = measure_socket_ping_ms(host, port)
    if socket_ms is None:
        return None

    lower = link.lower()
    if xray_bin and lower.startswith(("vless://", "vmess://", "trojan://")):
        xray_ms = measure_xray_ping_ms(link, xray_bin)
        if xray_ms is not None:
            return link, xray_ms
        return None if STRICT_XRAY_CHECK else (link, socket_ms)

    return None if STRICT_XRAY_CHECK else (link, socket_ms)


# ==================== مرحله ۳: مرتب‌سازی و ذخیره نهایی ====================
def save_healthy_configs(ranked_links: List[Tuple[str, float]], output_path: str = OUTPUT_FILE) -> None:
    tmp_path = f"{output_path}.{os.getpid()}.tmp"
    try:
        with open(tmp_path, "w", encoding="utf-8") as f:
            for link, _ in ranked_links:
                f.write(link + "\n")
        os.replace(tmp_path, output_path)
    except Exception:
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except OSError:
                pass
        raise


def main() -> None:
    print("=" * 60)
    print(f"🔄 شروع فرآیند سه‌مرحله‌ای - {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")

    raw_links: List[str] = []
    for source in PROXY_SOURCES:
        raw_links.extend(fetch_proxies_from_source(source))

    unique_raw = list(dict.fromkeys(raw_links))
    print(f"📥 لینک‌های خام یکتا: {len(unique_raw)}")

    valid_structured = filter_valid_structure(unique_raw)
    print(f"🧩 مرحله ۱ (ساختار سالم): {len(valid_structured)} لینک از {len(unique_raw)}")

    xray_bin = shutil.which("xray") if USE_XRAY_IF_AVAILABLE else None
    if xray_bin:
        print(f"🛡️ مرحله ۲: تست با Xray فعال است ({xray_bin}) | STRICT_XRAY={STRICT_XRAY_CHECK}")
    else:
        print("📡 مرحله ۲: تست اتصال سوکت/پینگ انجام می‌شود.")

    active_links: List[Tuple[str, float]] = []
    total = len(valid_structured)
    done = 0

    if total > 0:
        with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
            futures = [executor.submit(probe_link, item, xray_bin) for item in valid_structured]
            for future in as_completed(futures):
                done += 1
                res = future.result()
                if res is not None:
                    active_links.append(res)
                if done % 100 == 0 or done == total:
                    print(f"⏳ پیشرفت تست: {done}/{total} | فعال تا اینجا: {len(active_links)}")

    active_links.sort(key=lambda pair: pair[1])
    selected = active_links[:MAX_SAVED_CONFIGS]

    save_healthy_configs(selected, OUTPUT_FILE)

    print(f"✅ مرحله ۳: {len(selected)} کانفیگ سالم و فعال در {OUTPUT_FILE} ذخیره شد (قطع‌شده‌ها حذف شدند).")
    if selected:
        print(f"⚡ بهترین پینگ: {selected[0][1]} ms | بیشترین پینگ منتخب: {selected[-1][1]} ms")
    else:
        print("⚠️ هیچ کانفیگ فعالی از تست عبور نکرد؛ فایل خروجی خالی شد تا لینک‌های قطع‌شده ارسال نشوند.")

    print("=" * 60)


if __name__ == "__main__":
    main()
