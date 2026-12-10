#!/usr/bin/env python3
"""
اسکریپت جمع‌آوری لینک‌های پروکسی، ذخیره در texts.txt و ساخت اختیاری config.json
"""

import os
import re
import json
import base64
import urllib.parse
from datetime import datetime
from typing import List, Dict, Any, Optional

import requests

# ==================== تنظیمات ====================
PROXY_SOURCES = [
    "https://raw.githubusercontent.com/mahdibland/ShadowsocksAggregator/master/sub/sub_merge.txt",
    "https://raw.githubusercontent.com/freefq/free/master/v2",
    "https://raw.githubusercontent.com/ermaozi/get_subscribe/main/subscribe/v2ray.txt",
    "https://raw.githubusercontent.com/aiboboxx/v2rayfree/main/v2",
    "https://raw.githubusercontent.com/Pawdroid/Free-servers/main/sub",
]

GENERATE_XRAY_CONFIG = os.environ.get("GENERATE_XRAY_CONFIG", "true").strip().lower() in ("1", "true", "yes")


# ==================== توابع استخراج لینک ====================
def extract_proxy_links(text: str) -> List[str]:
    patterns = [
        r"vless://[^\s]+",
        r"vmess://[^\s]+",
        r"trojan://[^\s]+",
        r"ss://[^\s]+",
    ]
    links: List[str] = []
    for pattern in patterns:
        found = re.findall(pattern, text)
        links.extend(line.strip() for line in found if line.strip())
    return links


def try_decode_base64_blob(text: str) -> str:
    """اگر کل متن یک subscription به صورت Base64 باشد، سعی می‌کند دیکد کند."""
    compact = "".join(text.strip().split())
    if not compact or len(compact) < 32:
        return ""
    if not re.fullmatch(r"[A-Za-z0-9+/=_-]+", compact):
        return ""
    try:
        padded = compact + ("=" * (-len(compact) % 4))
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

        print(f"✅ {url.split('/')[-1]}: {len(proxies)} لینک")
        return proxies

    except Exception as e:
        print(f"❌ خطا در {url}: {e}")
        return []


# ==================== توابع تبدیل ====================
def fix_b64_padding(s: str) -> str:
    return s + ("=" * (-len(s) % 4))


def parse_vless(link: str) -> Optional[Dict[str, Any]]:
    try:
        rest = link[len("vless://"):]
        if "@" not in rest:
            return None
        uuid, rest = rest.split("@", 1)
        address_port, param_part = rest.split("?", 1) if "?" in rest else (rest, "")
        address_port = address_port.split("#", 1)[0]
        if ":" not in address_port:
            return None
        address, port_str = address_port.rsplit(":", 1)
        port = int(port_str.split("#", 1)[0].split("?", 1)[0])

        params: Dict[str, str] = {}
        if param_part:
            param_part = param_part.split("#", 1)[0]
            for p in param_part.split("&"):
                if "=" in p:
                    k, v = p.split("=", 1)
                    params[k] = urllib.parse.unquote(v)

        encryption = params.get("encryption", "none")
        if encryption in ("", '""', "%22%22"):
            encryption = "none"

        security = params.get("security", "none")
        network = params.get("type", "tcp")

        stream_settings: Dict[str, Any] = {
            "network": network,
            "security": security,
        }
        if security == "tls":
            stream_settings["tlsSettings"] = {
                "allowInsecure": True,
                "serverName": params.get("sni") or address,
            }
        if network == "ws":
            ws_headers = {}
            if params.get("host"):
                ws_headers["Host"] = params["host"]
            stream_settings["wsSettings"] = {
                "path": params.get("path") or "/",
                "headers": ws_headers,
            }

        return {
            "protocol": "vless",
            "settings": {
                "vnext": [
                    {
                        "address": address,
                        "port": port,
                        "users": [
                            {
                                "id": uuid,
                                "encryption": encryption,
                                "flow": params.get("flow", ""),
                                "level": 0,
                            }
                        ],
                    }
                ]
            },
            "streamSettings": stream_settings,
            "tag": "proxy",
        }
    except Exception as e:
        print(f"   خطا در vless: {e}")
        return None


def parse_vmess(link: str) -> Optional[Dict[str, Any]]:
    try:
        b64_part = link[len("vmess://"):].split("#", 1)[0].strip()
        decoded = base64.urlsafe_b64decode(fix_b64_padding(b64_part)).decode("utf-8")
        data = json.loads(decoded)
        if not isinstance(data, dict):
            return None

        address = str(data.get("add", "")).strip()
        port = int(data.get("port", 0))
        user_id = str(data.get("id", "")).strip()
        if not address or not port or not user_id:
            return None

        network = str(data.get("net", "tcp")).strip() or "tcp"
        security = str(data.get("tls", "none")).strip() or "none"

        stream_settings: Dict[str, Any] = {
            "network": network,
            "security": security,
        }
        if security == "tls":
            sni = str(data.get("sni") or data.get("host") or address).strip()
            stream_settings["tlsSettings"] = {
                "allowInsecure": True,
                "serverName": sni,
            }
        if network == "ws":
            headers = {}
            if data.get("host"):
                headers["Host"] = str(data["host"])
            stream_settings["wsSettings"] = {
                "path": str(data.get("path") or "/"),
                "headers": headers,
            }

        return {
            "protocol": "vmess",
            "settings": {
                "vnext": [
                    {
                        "address": address,
                        "port": port,
                        "users": [
                            {
                                "id": user_id,
                                "security": str(data.get("scy", "auto")),
                                "level": 0,
                            }
                        ],
                    }
                ]
            },
            "streamSettings": stream_settings,
            "tag": "proxy",
        }
    except Exception:
        return None


def parse_ss(link: str) -> Optional[Dict[str, Any]]:
    try:
        rest = link[len("ss://"):].split("#", 1)[0].split("?", 1)[0].strip()
        if "@" not in rest:
            return None
        b64_part, host_part = rest.split("@", 1)
        decoded = base64.urlsafe_b64decode(fix_b64_padding(b64_part)).decode("utf-8")
        if ":" not in decoded or ":" not in host_part:
            return None
        method, password = decoded.split(":", 1)
        address, port_str = host_part.rsplit(":", 1)
        port = int(port_str)

        return {
            "protocol": "shadowsocks",
            "settings": {
                "servers": [
                    {
                        "address": address,
                        "port": port,
                        "method": method,
                        "password": password,
                        "level": 0,
                    }
                ]
            },
            "tag": "proxy",
        }
    except Exception:
        return None


def build_config_from_links(links: List[str]) -> Dict[str, Any]:
    outbound: Optional[Dict[str, Any]] = None
    for link in links:
        if link.startswith("vless://"):
            outbound = parse_vless(link)
        elif link.startswith("vmess://"):
            outbound = parse_vmess(link)
        elif link.startswith("ss://"):
            outbound = parse_ss(link)

        if outbound:
            print(f"✅ استفاده از: {link[:50]}...")
            break

    if not outbound:
        print("⚠️ هیچ لینک معتبری یافت نشد، از حالت direct استفاده می‌شود")
        outbound = {"protocol": "freedom", "settings": {}, "tag": "direct"}

    return {
        "log": {"loglevel": "warning"},
        "inbounds": [
            {
                "port": 1080,
                "protocol": "socks",
                "listen": "127.0.0.1",
                "settings": {"auth": "noauth", "udp": True},
                "tag": "socks-in",
            },
            {
                "port": 8080,
                "protocol": "http",
                "listen": "127.0.0.1",
                "settings": {},
                "tag": "http-in",
            },
        ],
        "outbounds": [
            outbound,
            {"protocol": "freedom", "settings": {}, "tag": "direct"},
        ],
        "routing": {
            "rules": [
                {"type": "field", "ip": ["geoip:private"], "outboundTag": "direct"},
                {"type": "field", "network": "tcp,udp", "outboundTag": "proxy"},
            ]
        },
    }


# ==================== اصلی ====================
def main() -> None:
    print("=" * 60)
    print(f"🔄 شروع - {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")

    all_links: List[str] = []
    for source in PROXY_SOURCES:
        all_links.extend(fetch_proxies_from_source(source))

    unique_links = list(dict.fromkeys(all_links))
    print(f"📊 لینک‌های منحصربه‌فرد: {len(unique_links)}")

    with open("texts.txt", "w", encoding="utf-8") as f:
        for link in unique_links:
            f.write(link + "\n")
    print("💾 texts.txt ذخیره شد")

    if GENERATE_XRAY_CONFIG:
        config = build_config_from_links(unique_links)
        with open("config.json", "w", encoding="utf-8") as f:
            json.dump(config, f, indent=2, ensure_ascii=False)
        print("💾 config.json ذخیره شد")

        for out in config["outbounds"]:
            if out.get("protocol") == "vless":
                enc = out["settings"]["vnext"][0]["users"][0]["encryption"]
                print(f"🔧 مقدار encryption: '{enc}'")
                break

    print("=" * 60)


if __name__ == "__main__":
    main()
