#!/usr/bin/env python3
"""
ارسال خودکار کل کانفیگ‌های موجود در texts.txt به کانال تلگرام در بسته‌های منظم
همراه با درج تعداد کانفیگ‌های هر بسته در زیر همان پست.
"""

import os
import time
from typing import List
import requests

INPUT_FILE = os.environ.get("OUTPUT_FILE", "texts.txt").strip()
BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
CHANNEL_ID = os.environ.get("TELEGRAM_CHANNEL_ID", "").strip()
CHANNEL_TAG = os.environ.get("CHANNEL_TAG", "@Channel").strip()

# حداکثر تعداد کانفیگ در هر پست (با رعایت محدودیت ۴۰۹۶ کاراکتر تلگرام)
CONFIGS_PER_POST = int(os.environ.get("CONFIGS_PER_POST", "15"))
MAX_MSG_LEN = 3900


def load_configs(path: str) -> List[str]:
    if not os.path.exists(path):
        return []
    with open(path, "r", encoding="utf-8") as f:
        lines = [line.strip() for line in f.readlines() if line.strip()]
    return lines


def build_batches(configs: List[str], batch_size: int) -> List[List[str]]:
    batches: List[List[str]] = []
    current: List[str] = []
    current_len = 0

    header_footer_reserve = 220
    for cfg in configs:
        line_cost = len(cfg) + 1
        reached_count = len(current) >= max(1, batch_size)
        reached_chars = (current_len + line_cost + header_footer_reserve) > MAX_MSG_LEN

        if current and (reached_count or reached_chars):
            batches.append(current)
            current = []
            current_len = 0

        current.append(cfg)
        current_len += line_cost

    if current:
        batches.append(current)
    return batches


def format_post(batch: List[str], batch_index: int, total_batches: int) -> str:
    body = "\n".join(batch)
    return (
        f"🚀 بسته #{batch_index} از {total_batches} | {CHANNEL_TAG}\n\n"
        f"{body}\n\n"
        f"📊 تعداد کانفیگ‌های این بسته: {len(batch)} عدد"
    )


def send_telegram_message(token: str, chat_id: str, text: str) -> bool:
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    payload = {
        "chat_id": chat_id,
        "text": text,
        "disable_web_page_preview": True,
    }
    resp = requests.post(url, json=payload, timeout=20)
    if resp.status_code == 200 and resp.json().get("ok"):
        return True
    print(f"❌ خطای ارسال تلگرام: {resp.status_code} - {resp.text[:200]}")
    return False


def main() -> None:
    if not BOT_TOKEN or not CHANNEL_ID:
        print("⚠️ TELEGRAM_BOT_TOKEN یا TELEGRAM_CHANNEL_ID تنظیم نشده است؛ ارسال تلگرام انجام نشد.")
        return

    configs = load_configs(INPUT_FILE)
    if not configs:
        print(f"⚠️ فایل {INPUT_FILE} خالی است؛ هیچ پستی به کانال ارسال نشد.")
        return

    batches = build_batches(configs, CONFIGS_PER_POST)
    total_batches = len(batches)
    print(f"📤 آماده‌سازی ارسال {len(configs)} کانفیگ در {total_batches} بسته به {CHANNEL_ID}...")

    sent_count = 0
    for idx, batch in enumerate(batches, start=1):
        msg = format_post(batch, idx, total_batches)
        if send_telegram_message(BOT_TOKEN, CHANNEL_ID, msg):
            sent_count += 1
            print(f"✅ بسته {idx}/{total_batches} ({len(batch)} کانفیگ) ارسال شد.")
        time.sleep(1.2)

    print(f"🏁 پایان ارسال: {sent_count}/{total_batches} بسته با موفقیت در کانال منتشر شد.")


if __name__ == "__main__":
    main()
