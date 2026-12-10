#!/usr/bin/env python3
"""
آپدیت خودکار کانفیگ‌ها هر ۲ ساعت یک‌بار:
پالایش با اولویت کیفیت، تغییر نام همه کانفیگ‌ها به @v2reyonline و جایگزینی کامل texts.txt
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

PROXY_SOURCES = [
    "https://raw.githubusercontent.com/mahdibland/ShadowsocksAggregator/master/sub/sub_merge.txt",
    "https://raw.githubusercontent.com/freefq/free/master/v2",
    "https://raw.githubusercontent.com/ermaozi/get_subscribe/main/subscribe/v2ray.txt",
    "https://raw.githubusercontent.com/Pawdroid/Free-servers/main/sub",
    "https://raw.githubusercontent.com/barry-far/V2ray-Config/main/All_Configs_Sub.txt",
]

CHANNEL_TAG = os.environ.get("CHANNEL_TAG", "@v2reyonline").strip()
OUTPUT_FILE = os.environ.get("OUTPUT_FILE", "texts.txt").strip()
MAX_WORKERS = int(os.environ.get("TEST_WORKERS", "35"))
CONNECT_TIMEOUT = float(os.environ.get("CONNECT_TIMEOUT", "4.0"))
MAX_PING_MS = float(os.environ.get("MAX_PING_MS", "3500"))
MAX_XRAY_CANDIDATES = int(os.environ.get("MAX_XRAY_CANDIDATES", "500"))
MAX_SAVED_CONFIGS = int(os.environ.get("MAX_SAVED_CONFIGS", "100"))
STRICT_XRAY_CHECK = os.environ.get("STRICT_XRAY", "true").strip().lower() in ("1", "true", "yes")
ALLOW_SOCKET_FALLBACK = os.environ.get("SOCKET_FALLBACK", "true").strip().lower() in ("1", "true", "yes")
TEST_URL = os.environ.get("TEST_URL", "http://cp.cloudflare.com/generate_204").strip()

SUPPORTED_SCHEMES = ("vless://", "vmess://", "trojan://")

_DEBUG_LOCK = threading.Lock()
_DEBUG_ERRORS_SHOWN = 0


def log_xray_debug(msg: str) -> None:
    global _DEBUG_ERRORS_SHOWN
    with _DEBUG_LOCK:
        if _DEBUG_ERRORS_SHOWN < 8:
            _DEBUG_ERRORS_SHOWN += 1
            print(f"🔎 تشخیص تست Xray: {msg}")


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


def is_domain(value: str) -> bool:
    v = value.strip().strip(".")
    if not v or is_ip_address(v):
        return False
    return "." in v and not v.replace(".", "").isdigit()


def find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def normalize_link_key(link: str) -> str:
    return link.split("#", 1)[0].strip()


def rename_config_to_channel(link: str, channel_name: str, index: Optional[int] = None) -> str:
    cleaned = link.strip()
    base_label = channel_name.strip() or "@v2reyonline"
    final_label = f"{base_label} | {index}" if index is not None else base_label
    lower = cleaned.lower()

    if lower.startswith("vmess://"):
        try:
            b64_part = cleaned[len("vmess://"):].split("#", 1)[0].strip()
            decoded_str = base64.urlsafe_b64decode(fix_b64_padding(b64_part)).decode("utf-8")
            data = json.loads(decoded_str)
            if isinstance(data, dict):
                data["ps"] = final_label
                new_b64 = base64.b64encode(
                    json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
                ).decode("utf-8")
                return f"vmess://{new_b64}"
        except Exception:
            pass

    body_without_tag = cleaned.split("#", 1)[0].strip()
    encoded_tag = urllib.parse.quote(final_label, safe="")
    return f"{body_without_tag}#{encoded_tag}"


def compute_quality_penalty_ms(
    protocol: str,
    port: int,
    security: str,
    network: str,
    host_addr: str,
    sni: str,
    ws_host: str,
) -> float:
    penalty = 0.0
    if protocol == "vless":
        penalty -= 200.0
    elif protocol == "trojan":
        penalty -= 100.0

    if security == "tls":
        penalty -= 250.0
    elif security == "reality":
        penalty -= 150.0
    else:
        penalty += 500.0

    if port == 443:
        penalty -= 150.0
    elif port in (80, 8080, 8880, 2052, 2082, 2086, 2095):
        penalty += 350.0

    if sni and ws_host:
        penalty -= 150.0
    elif sni or ws_host:
        penalty -= 50.0

    if is_domain(sni or ws_host or host_addr):
        penalty -= 100.0

    if network in ("ws", "grpc", "tcp"):
        penalty -= 50.0

    return penalty


def extract_raw_links(text: str) -> List[str]:
    pattern = r"(?:vless|vmess|trojan)://[^\s<>\"']+"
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


def build_quality_outbound(link: str) -> Optional[Tuple[Dict[str, Any], str, int, float]]:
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

            if security == "none" and port in (80, 8080, 8880):
                return None
            if network == "ws" and security == "tls" and not ws_host and not sni:
                return None

            effective_sni = sni or ws_host or (host if is_domain(host) else "")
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
            penalty = compute_quality_penalty_ms("vmess", port, security, network, host, sni, ws_host)
            return outbound, host, port, penalty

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

            if security == "none" and port in (80, 8080, 8880):
                return None
            if network == "ws" and security == "tls" and not ws_host and not sni:
                return None

            stream = {"security": security}
            if security == "tls":
                effective_sni = sni or ws_host or (host if is_domain(host) else "")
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
            penalty = compute_quality_penalty_ms("vless", port, security, network, host, sni, ws_host)
            return outbound, host, port, penalty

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

            if security == "none" and port in (80, 8080, 8880):
                return None
            if network == "ws" and security == "tls" and not ws_host and not sni:
                return None

            stream = {"security": security}
            if security == "tls":
                effective_sni = sni or ws_host or (host if is_domain(host) else "")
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
            penalty = compute_quality_penalty_ms("trojan", port, security, network, host, sni, ws_host)
            return outbound, host, port, penalty

    except Exception:
        return None
    return None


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


def save_healthy_configs(
    ranked_links: List[Tuple[str, float]],
    output_path: str = OUTPUT_FILE,
    channel_tag: str = CHANNEL_TAG,
) -> None:
    tmp_path = f"{output_path}.{os.getpid()}.tmp"
    try:
        with open(tmp_path, "w", encoding="utf-8") as f:
            for idx, (link, _) in enumerate(ranked_links, start=1):
                renamed = rename_config_to_channel(link, channel_tag, index=idx)
                f.write(renamed + "\n")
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
    print(f"🔄 شروع آپدیت و پالایش کانفیگ‌ها ({CHANNEL_TAG}) - {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")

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

    parsed_items: List[Tuple[str, Dict[str, Any], str, int, float]] = []
    for link in unique_raw:
        built = build_quality_outbound(link)
        if built is not None:
            outbound, host, port, penalty = built
            parsed_items.append((link, outbound, host, port, penalty))

    print(f"🧩 مرحله ۱ (استاندارد و باکیفیت): {len(parsed_items)} لینک از {len(unique_raw)}")

    socket_passed: List[Tuple[str, Dict[str, Any], float, float]] = []
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as executor:
        future_map = {
            executor.submit(measure_socket_ping_ms, host, port): (link, outbound, penalty)
            for link, outbound, host, port, penalty in parsed_items
        }
        for future in as_completed(future_map):
            ms = future.result()
            if ms is not None:
                link, outbound, penalty = future_map[future]
                socket_passed.append((link, outbound, ms, penalty))

    socket_passed.sort(key=lambda x: x[2] + x[3])
    print(f"📡 مرحله ۲-الف (پاسخ سوکت معتبر): {len(socket_passed)} لینک")

    xray_bin = shutil.which("xray")
    xray_verified: List[Tuple[str, float]] = []

    if xray_bin:
        candidates = socket_passed[:MAX_XRAY_CANDIDATES]
        print(f"🛡️ مرحله ۲-ب: تست Xray روی {len(candidates)} کاندید اولویت‌دار...")
        with ThreadPoolExecutor(max_workers=min(MAX_WORKERS, 16)) as executor:
            future_map = {
                executor.submit(measure_xray_real_ping_ms, outbound, xray_bin): (link, sock_ms, penalty)
                for link, outbound, sock_ms, penalty in candidates
            }
            done = 0
            for future in as_completed(future_map):
                done += 1
                real_ms = future.result()
                link, sock_ms, penalty = future_map[future]
                if real_ms is not None:
                    xray_verified.append((link, real_ms + penalty))
                elif not STRICT_XRAY_CHECK:
                    xray_verified.append((link, sock_ms + 1500.0 + penalty))

                if done % 100 == 0 or done == len(candidates):
                    print(f"⏳ پیشرفت تست Xray: {done}/{len(candidates)} | تاییدشده: {len(xray_verified)}")

    if xray_verified:
        xray_verified.sort(key=lambda pair: pair[1])
        selected = xray_verified[:MAX_SAVED_CONFIGS]
        mode_note = "اولویت‌دار تاییدشده Xray"
    elif ALLOW_SOCKET_FALLBACK and socket_passed:
        selected = [(link, sock_ms + penalty) for link, _, sock_ms, penalty in socket_passed[:MAX_SAVED_CONFIGS]]
        mode_note = "اولویت‌دار سریع‌ترین سوکت (fallback)"
    else:
        selected = []
        mode_note = "خالی"

    save_healthy_configs(selected, OUTPUT_FILE, CHANNEL_TAG)

    print(f"✅ مرحله ۳: {len(selected)} کانفیگ با نام «{CHANNEL_TAG}» ({mode_note}) جایگزین قبلی‌ها در {OUTPUT_FILE} شد.")
    print("=" * 60)


if __name__ == "__main__":
    main()
