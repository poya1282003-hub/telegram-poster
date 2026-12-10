#!/usr/bin/env python3
"""
اسکریپت جمع‌آوری، پالایش کیفی، تست با Xray و جایگزینی کامل texts.txt در هر اجرا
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
import threading
import urllib.parse
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime
from typing import List, Dict, Any, Optional, Tuple

import requests

# ==================== منابع و تنظیمات ====================
PROXY_SOURCES = [
    "https://raw.githubusercontent.com/mahdibland/ShadowsocksAggregator/master/sub/sub_merge.txt",
    "https://raw.githubusercontent.com/freefq/free/master/v2",
    "https://raw.githubusercontent.com/ermaozi/get_subscribe/main/subscribe/v2ray.txt",
    "https://raw.githubusercontent.com/Pawdroid/Free-servers/main/sub",
    "https://raw.githubusercontent.com/barry-far/V2ray-Config/main/All_Configs_Sub.txt",
]

OUTPUT_FILE = os.environ.get("OUTPUT_FILE", "texts.txt").strip()
MAX_WORKERS = int(os.environ.get("TEST_WORKERS", "35"))
CONNECT_TIMEOUT = float(os.environ.get("CONNECT_TIMEOUT", "4.0"))
MAX_PING_MS = float(os.environ.get("MAX_PING_MS", "3500"))
MAX_XRAY_CANDIDATES = int(os.environ.get("MAX_XRAY_CANDIDATES", "500"))
MAX_SAVED_CONFIGS = int(os.environ.get("MAX_SAVED_CONFIGS", "100"))
STRICT_XRAY_CHECK = os.environ.get("STRICT_XRAY", "true").strip().lower() in ("1", "true", "yes")
ALLOW_SOCKET_FALLBACK = os.environ.get("SOCKET_FALLBACK", "true").strip().lower() in ("1", "true", "yes")
TEST_URL = os.environ.get("TEST_URL", "http://cp.cloudflare.com/generate_204").strip()

SUPPORTED_SCHEMES = ("vless://", "vmess://", "trojan://", "ss://")
VALID_SS_METHODS = {
    "aes-128-gcm",
    "aes-256-gcm",
    "chacha20-ietf-poly1305",
    "2022-blake3-aes-128-gcm",
    "2022-blake3-aes-256-gcm",
    "2022-blake3-chacha20-poly1305",
}

_DEBUG_LOCK = threading.Lock()
_DEBUG_ERRORS_SHOWN = 0


def log_xray_debug(msg: str) -> None:
    global _DEBUG_ERRORS_SHOWN
    with _DEBUG_LOCK:
        if _DEBUG_ERRORS_SHOWN < 8:
            _DEBUG_ERRORS_SHOWN += 1
            print(f"🔎 تشخیص تست Xray: {msg}")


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
    if h in ("127.0.0.1", "0.0.0.0", "localhost", "::1"):
        return False
    return True


def is_ip_address(value: str) -> bool:
    v = value.strip().strip("[]")
    try:
        socket.inet_pton(socket.AF_INET, v)
        return True
    except OSError:
        try:
            socket.inet_pton(socket.AF_INET6, v)
            return True
        except OSError:
            return False


def find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def normalize_link_key(link: str) -> str:
    return link.split("#", 1)[0].strip()


# ==================== مرحله ۱: دریافت و پالایش کیفی ====================
def extract_raw_links(text: str) -> List[str]:
    pattern = r"(?:vless|vmess|trojan|ss)://[^\s<>\"']+"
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


def _attach_transport(stream: Dict[str, Any], network: str, path: str, host_header: str) -> Optional[Dict[str, Any]]:
    if network in ("tcp", "raw"):
        stream["network"] = "tcp"
        return stream
    if network == "ws":
        stream["network"] = "ws"
        headers: Dict[str, str] = {}
        if host_header:
            headers["Host"] = host_header
        stream["wsSettings"] = {
            "path": path if path.startswith("/") else f"/{path}" if path else "/",
            "headers": headers,
        }
        return stream
    if network == "grpc":
        stream["network"] = "grpc"
        stream["grpcSettings"] = {
            "serviceName": path.lstrip("/"),
        }
        return stream
    return None


def build_xray_outbound(link: str) -> Optional[Tuple[Dict[str, Any], str, int]]:
    cleaned = link.strip()
    lower = cleaned.lower()
    if not lower.startswith(SUPPORTED_SCHEMES):
        return None

    try:
        if lower.startswith("vmess://"):
            b64_part = cleaned[len("vmess://"):].split("#", 1)[0].strip()
            if not b64_part:
                return None
            data = json.loads(base64.urlsafe_b64decode(fix_b64_padding(b64_part)).decode("utf-8"))
            if not isinstance(data, dict):
                return None

            host = str(data.get("add", "")).strip().strip("[]")
            port = int(data.get("port", 0))
            uid = str(data.get("id", "")).strip()
            if not uid or not is_valid_host(host) or not is_valid_port(port):
                return None

            network = str(data.get("net", "tcp")).strip().lower() or "tcp"
            tls_raw = str(data.get("tls", "")).strip().lower()
            security = "tls" if tls_raw in ("tls", "1", "true") else "none"

            ws_host = str(data.get("host", "")).strip()
            sni = str(data.get("sni", "")).strip()
            path = str(data.get("path") or "/").strip()

            if network == "ws" and security == "tls" and not ws_host and not sni and is_ip_address(host):
                return None

            effective_sni = sni or ws_host or (host if not is_ip_address(host) else "")
            if security == "tls" and not effective_sni:
                return None

            stream: Dict[str, Any] = {"security": security}
            if security == "tls":
                stream["tlsSettings"] = {
                    "allowInsecure": True,
                    "serverName": effective_sni,
                }

            host_hdr = ws_host or effective_sni
            if _attach_transport(stream, network, path, host_hdr) is None:
                return None

            scy = str(data.get("scy") or "auto").strip().lower()
            if scy not in ("auto", "aes-128-gcm", "chacha20-poly1305", "none", "zero"):
                scy = "auto"

            outbound = {
                "protocol": "vmess",
                "settings": {
                    "vnext": [{
                        "address": host,
                        "port": port,
                        "users": [{
                            "id": uid,
                            "security": scy,
                            "level": 0,
                        }],
                    }]
                },
                "streamSettings": stream,
                "tag": "proxy",
            }
            return outbound, host, port

        parsed = urllib.parse.urlsplit(cleaned)
        qs = dict(urllib.parse.parse_qsl(parsed.query))

        if lower.startswith("vless://"):
            uuid = urllib.parse.unquote(parsed.username or "").strip()
            host = (parsed.hostname or "").strip("[]")
            port = int(parsed.port or 0)
            if not uuid or not is_valid_host(host) or not is_valid_port(port):
                return None

            encryption = (qs.get("encryption") or "none").strip()
            if encryption in ('""', "%22%22", ""):
                encryption = "none"

            network = (qs.get("type") or "tcp").strip().lower()
            security = (qs.get("security") or "none").strip().lower()
            if security in ("", "0", "false"):
                security = "none"

            sni = (qs.get("sni") or "").strip()
            ws_host = (qs.get("host") or "").strip()
            path = (qs.get("path") or qs.get("serviceName") or "/").strip()

            if network == "ws" and security == "tls" and not ws_host and not sni and is_ip_address(host):
                return None

            stream = {"security": security}
            if security == "tls":
                effective_sni = sni or ws_host or (host if not is_ip_address(host) else "")
                if not effective_sni:
                    return None
                stream["tlsSettings"] = {
                    "allowInsecure": True,
                    "serverName": effective_sni,
                }
            elif security == "reality":
                pbk = (qs.get("pbk") or "").strip()
                if not pbk or not sni:
                    return None
                stream["realitySettings"] = {
                    "show": False,
                    "serverName": sni,
                    "fingerprint": (qs.get("fp") or "chrome").strip() or "chrome",
                    "publicKey": pbk,
                    "shortId": (qs.get("sid") or "").strip(),
                    "spiderX": (qs.get("spx") or "/").strip() or "/",
                }
            elif security != "none":
                return None

            host_hdr = ws_host or sni
            if _attach_transport(stream, network, path, host_hdr) is None:
                return None

            flow = (qs.get("flow") or "").strip()
            if security != "reality" and "vision" in flow.lower():
                flow = ""

            outbound = {
                "protocol": "vless",
                "settings": {
                    "vnext": [{
                        "address": host,
                        "port": port,
                        "users": [{
                            "id": uuid,
                            "encryption": encryption,
                            "flow": flow,
                            "level": 0,
                        }],
                    }]
                },
                "streamSettings": stream,
                "tag": "proxy",
            }
            return outbound, host, port

        if lower.startswith("trojan://"):
            password = urllib.parse.unquote(parsed.username or "").strip()
            host = (parsed.hostname or "").strip("[]")
            port = int(parsed.port or 0)
            if not password or not is_valid_host(host) or not is_valid_port(port):
                return None

            network = (qs.get("type") or "tcp").strip().lower()
            security = (qs.get("security") or "tls").strip().lower()
            if security in ("", "tls"):
                security = "tls"
            elif security != "none":
                return None

            sni = (qs.get("sni") or "").strip()
            ws_host = (qs.get("host") or "").strip()
            path = (qs.get("path") or qs.get("serviceName") or "/").strip()

            stream = {"security": security}
            if security == "tls":
                effective_sni = sni or ws_host or (host if not is_ip_address(host) else "")
                if not effective_sni:
                    return None
                stream["tlsSettings"] = {
                    "allowInsecure": True,
                    "serverName": effective_sni,
                }

            host_hdr = ws_host or sni
            if _attach_transport(stream, network, path, host_hdr) is None:
                return None

            outbound = {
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
            return outbound, host, port

        if lower.startswith("ss://"):
            body = cleaned[len("ss://"):].split("#", 1)[0].split("?", 1)[0].strip()
            if "@" in body:
                user_b64, host_part = body.rsplit("@", 1)
                decoded_user = base64.urlsafe_b64decode(fix_b64_padding(user_b64)).decode("utf-8", errors="ignore")
                if ":" not in decoded_user:
                    decoded_user = urllib.parse.unquote(user_b64)
            else:
                decoded_all = base64.urlsafe_b64decode(fix_b64_padding(body)).decode("utf-8", errors="ignore")
                if "@" not in decoded_all:
                    return None
                decoded_user, host_part = decoded_all.rsplit("@", 1)

            if ":" not in decoded_user or ":" not in host_part:
                return None

            method, password = decoded_user.split(":", 1)
            method = method.strip().lower()
            if method not in VALID_SS_METHODS or not password:
                return None

            host, port_str = host_part.rsplit(":", 1)
            host = host.strip().strip("[]")
            if not is_valid_host(host) or not is_valid_port(port_str):
                return None
            port = int(port_str)

            outbound = {
                "protocol": "shadowsocks",
                "settings": {
                    "servers": [{
                        "address": host,
                        "port": port,
                        "method": method,
                        "password": password,
                    }]
                },
                "tag": "proxy",
            }
            return outbound, host, port

    except Exception:
        return None
    return None


# ==================== مرحله ۲: تست سوکت و تست Xray ====================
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


def measure_xray_real_ping_ms(outbound: Dict[str, Any], xray_bin: str) -> Optional[float]:
    local_port = find_free_port()
    xray_cfg = {
        "log": {"loglevel": "error"},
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
            [xray_bin, "run", "-c", tmp_path],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        time.sleep(0.45)
        if proc.poll() is not None:
            out_txt = (proc.stdout.read() if proc.stdout else "").strip()
            err_txt = (proc.stderr.read() if proc.stderr else "").strip()
            log_xray_debug(f"exited early ({outbound.get('protocol')}): {(err_txt or out_txt)[:160]}")
            return None

        proxies = {
            "http": f"socks5h://127.0.0.1:{local_port}",
            "https": f"socks5h://127.0.0.1:{local_port}",
        }
        t0 = time.perf_counter()
        resp = requests.get(TEST_URL, proxies=proxies, timeout=CONNECT_TIMEOUT + 1.5)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0

        if resp.status_code in (200, 204) and elapsed_ms <= MAX_PING_MS:
            return round(elapsed_ms, 1)
        log_xray_debug(f"status={resp.status_code} elapsed={elapsed_ms:.0f}ms ({outbound.get('protocol')})")
        return None
    except Exception as e:
        log_xray_debug(f"{outbound.get('protocol')}: {type(e).__name__}: {str(e)[:120]}")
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


# ==================== مرحله ۳: جایگزینی کامل فایل خروجی ====================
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
    print(f"🔄 شروع فرآیند پالایش و جایگزینی کانفیگ‌ها - {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")

    raw_links: List[str] = []
    for source in PROXY_SOURCES:
        raw_links.extend(fetch_proxies_from_source(source))

    deduped: Dict[str, str] = {}
    for link in raw_links:
        key = normalize_link_key(link)
        if key and key not in deduped:
            deduped[key] = link

    unique_raw = list(deduped.values())
    print(f"📥 لینک‌های خام یکتا: {len(unique_raw)}")

    parsed_items: List[Tuple[str, Dict[str, Any], str, int]] = []
    for link in unique_raw:
        built = build_xray_outbound(link)
        if built is not None:
            outbound, host, port = built
            parsed_items.append((link, outbound, host, port))

    print(f"🧩 مرحله ۱ (ساختار و کیفیت معتبر): {len(parsed_items)} لینک از {len(unique_raw)}")

    socket_passed: List[Tuple[str, Dict[str, Any], float]] = []
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        future_map = {
            executor.submit(measure_socket_ping_ms, host, port): (link, outbound)
            for link, outbound, host, port in parsed_items
        }
        for future in as_completed(future_map):
            ms = future.result()
            if ms is not None:
                link, outbound = future_map[future]
                socket_passed.append((link, outbound, ms))

    socket_passed.sort(key=lambda x: x[2])
    print(f"📡 مرحله ۲-الف (پاسخ سوکت زیر {MAX_PING_MS}ms): {len(socket_passed)} لینک")

    xray_bin = shutil.which("xray")
    xray_verified: List[Tuple[str, float]] = []

    if xray_bin:
        candidates = socket_passed[:MAX_XRAY_CANDIDATES]
        print(f"🛡️ مرحله ۲-ب: تست Xray روی {len(candidates)} کاندید سریع‌تر...")
        with ThreadPoolExecutor(max_workers=min(MAX_WORKERS, 16)) as executor:
            future_map = {
                executor.submit(measure_xray_real_ping_ms, outbound, xray_bin): (link, sock_ms)
                for link, outbound, sock_ms in candidates
            }
            done = 0
            for future in as_completed(future_map):
                done += 1
                real_ms = future.result()
                link, sock_ms = future_map[future]
                if real_ms is not None:
                    xray_verified.append((link, real_ms))
                elif not STRICT_XRAY_CHECK:
                    xray_verified.append((link, sock_ms + 1500.0))

                if done % 100 == 0 or done == len(candidates):
                    print(f"⏳ پیشرفت تست Xray: {done}/{len(candidates)} | تاییدشده: {len(xray_verified)}")

    if xray_verified:
        xray_verified.sort(key=lambda pair: pair[1])
        selected = xray_verified[:MAX_SAVED_CONFIGS]
        mode_note = "تاییدشده Xray"
    elif ALLOW_SOCKET_FALLBACK and socket_passed:
        selected = [(link, sock_ms) for link, _, sock_ms in socket_passed[:MAX_SAVED_CONFIGS]]
        mode_note = "پالایش‌شده سریع‌ترین سوکت (fallback)"
    else:
        selected = []
        mode_note = "خالی"

    save_healthy_configs(selected, OUTPUT_FILE)

    print(f"✅ مرحله ۳: {len(selected)} کانفیگ ({mode_note}) جایگزین قبلی‌ها در {OUTPUT_FILE} شد.")
    if selected:
        print(f"⚡ بهترین پینگ: {selected[0][1]} ms | بیشترین پینگ منتخب: {selected[-1][1]} ms")
    else:
        print("⚠️ هیچ کانفیگی ذخیره نشد.")
    print("=" * 60)


if __name__ == "__main__":
    main()
