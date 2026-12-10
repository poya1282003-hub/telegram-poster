#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import os
import sys
import json
import time
import base64
import html
import urllib.parse
from datetime import datetime
from zoneinfo import ZoneInfo

import requests
import jdatetime


# ==================================================
# تنظیمات اصلی
# ==================================================

print("=" * 50)
print("🤖 شروع ربات ارسال کانفیگ")
print("=" * 50)

TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
CHANNEL = os.environ.get("TELEGRAM_CHANNEL_ID", "").strip()

STATE_FILE = os.environ.get("STATE_FILE", "last_line.txt").strip()
CONFIG_FILE = os.environ.get("CONFIG_FILE", "texts.txt").strip()

MAX_LINES = int(os.environ.get("MAX_LINES", "3"))
MAX_RETRIES = int(os.environ.get("MAX_RETRIES", "3"))
REQUEST_TIMEOUT = int(os.environ.get("REQUEST_TIMEOUT", "30"))
LOOP_CONFIGS = os.environ.get("LOOP_CONFIGS", "true").strip().lower() in ("1", "true", "yes")

POST_NAME = os.environ.get("POST_NAME", "@v2reyonline").strip()
UPDATE_TEXT = os.environ.get("UPDATE_TEXT", "✓ هر ۳۰ دقیقه آپدیت").strip()

TEHRAN_TIMEZONE = ZoneInfo("Asia/Tehran")

SUPPORTED_PROTOCOLS = (
    "vmess://",
    "vless://",
    "trojan://",
    "ss://",
    "ssr://",
    "hysteria://",
    "hysteria2://",
    "hy2://",
    "tuic://",
    "wireguard://",
)

FLAGS = [
    "🇨🇭", "🇺🇸", "🇬🇧", "🇩🇪", "🇨🇦", "🇫🇷",
    "🇮🇹", "🇯🇵", "🇰🇷", "🇸🇪", "🇳🇱", "🇦🇺",
    "🇳🇿", "🇸🇬", "🇹🇷", "🇷🇺", "🇧🇷", "🇮🇳",
    "🇨🇳", "🇪🇸", "🇵🇹", "🇬🇷", "🇫🇮", "🇳🇴",
    "🇩🇰", "🇦🇹", "🇧🇪", "🇮🇪", "🇵🇱", "🇨🇿",
    "🇭🇺", "🇷🇴", "🇺🇦", "🇮🇱", "🇦🇪", "🇸🇦",
    "🇿🇦", "🇲🇽", "🇦🇷", "🇨🇱",
]


# ==================================================
# بررسی تنظیمات
# ==================================================

if not TOKEN or not CHANNEL:
    print("❌ توکن یا آیدی کانال تنظیم نشده است!")
    sys.exit(1)

if MAX_LINES < 1:
    print("❌ مقدار MAX_LINES باید بزرگ‌تر یا مساوی ۱ باشد.")
    sys.exit(1)

print("✅ تنظیمات تلگرام صحیح است.")


# ==================================================
# خواندن و ذخیره امن شمارنده
# ==================================================

def read_last_line() -> int:
    try:
        with open(STATE_FILE, "r", encoding="utf-8") as file:
            content = file.read().strip()

        if not content:
            return 0

        number = int(content)
        if number < 0:
            print("⚠️ مقدار منفی در فایل شمارنده یافت شد؛ روی 0 تنظیم می‌شود.")
            return 0

        return number

    except FileNotFoundError:
        print(f"⚠️ فایل {STATE_FILE} وجود ندارد. شروع از کانفیگ اول (0).")
        return 0

    except ValueError as error:
        print(f"⚠️ محتوای نامعتبر در {STATE_FILE} ({error}). شروع از 0.")
        return 0

    except Exception as error:
        print(f"❌ خطا در خواندن شمارنده: {error}")
        raise


def save_last_line(number: int) -> None:
    temporary_file = f"{STATE_FILE}.{os.getpid()}.tmp"

    try:
        with open(temporary_file, "w", encoding="utf-8") as file:
            file.write(str(number))
            file.flush()
            os.fsync(file.fileno())

        os.replace(temporary_file, STATE_FILE)
        print(f"💾 شمارنده جدید ذخیره شد: {number}")

    except Exception:
        if os.path.exists(temporary_file):
            try:
                os.remove(temporary_file)
            except OSError:
                pass
        raise


# ==================================================
# خواندن کانفیگ‌ها
# ==================================================

def read_configs() -> list[str]:
    try:
        with open(CONFIG_FILE, "r", encoding="utf-8-sig") as file:
            lines = []
            for raw_line in file:
                line = raw_line.strip()
                if not line:
                    continue
                if line.startswith("#") and "://" not in line:
                    continue
                lines.append(line)

        print(f"📄 تعداد کانفیگ‌های معتبر در {CONFIG_FILE}: {len(lines)}")
        return lines

    except FileNotFoundError:
        print(f"❌ فایل {CONFIG_FILE} پیدا نشد!")
        raise

    except Exception as error:
        print(f"❌ خطا در خواندن کانفیگ‌ها: {error}")
        raise


# ==================================================
# ساخت نام جدید و اصلاح لینک‌ها
# ==================================================

def make_new_name(link_number: int) -> str:
    flag = FLAGS[link_number % len(FLAGS)]
    return f"{flag}  {POST_NAME} {UPDATE_TEXT}".strip()


def fix_vmess(link: str, link_number: int) -> str:
    try:
        prefix = "vmess://"
        raw_payload = link[len(prefix):].strip()
        encoded_part = raw_payload.split("#", 1)[0].strip()

        if not encoded_part:
            return link

        padding = "=" * (-len(encoded_part) % 4)
        decoded_bytes = base64.urlsafe_b64decode(encoded_part + padding)
        config = json.loads(decoded_bytes.decode("utf-8"))

        if not isinstance(config, dict):
            print("   ⚠️ ساختار JSON در VMESS دیکشنری نیست؛ لینک بدون تغییر ماند.")
            return link

        config["ps"] = make_new_name(link_number)

        new_json = json.dumps(
            config,
            ensure_ascii=False,
            separators=(",", ":")
        )
        new_encoded = base64.b64encode(new_json.encode("utf-8")).decode("ascii")

        print("   ✅ VMESS اصلاح شد.")
        return prefix + new_encoded

    except Exception as error:
        print(f"   ⚠️ خطا در پردازش VMESS: {error}")
        return link


def fix_standard_link(link: str, link_number: int) -> str:
    try:
        parsed = urllib.parse.urlsplit(link)
        new_name = make_new_name(link_number)
        new_fragment = urllib.parse.quote(new_name, safe="")

        fixed_link = urllib.parse.urlunsplit((
            parsed.scheme,
            parsed.netloc,
            parsed.path,
            parsed.query,
            new_fragment,
        ))
        print("   ✅ لینک استاندارد اصلاح شد.")
        return fixed_link

    except Exception as error:
        print(f"   ⚠️ خطا در اصلاح نام لینک: {error}")
        return link


def fix_and_modify_link(original_link: str, link_number: int) -> str:
    cleaned = original_link.strip()
    if not cleaned:
        return cleaned

    lower_link = cleaned.lower()

    if lower_link.startswith("vmess://"):
        return fix_vmess(cleaned, link_number)

    if lower_link.startswith(SUPPORTED_PROTOCOLS):
        return fix_standard_link(cleaned, link_number)

    print("   ⚠️ پروتکل پشتیبانی‌نشده یا نامعتبر؛ لینک بدون تغییر باقی ماند.")
    return cleaned


# ==================================================
# تاریخ شمسی و ساخت پیام تلگرام
# ==================================================

def get_shamsi_datetime() -> jdatetime.datetime:
    now = datetime.now(TEHRAN_TIMEZONE)
    return jdatetime.datetime.fromgregorian(datetime=now)


def build_message(lines: list[str], post_number: int) -> str:
    shamsi = get_shamsi_datetime()
    date_text = shamsi.strftime("%Y/%m/%d")
    time_text = shamsi.strftime("%H:%M")

    safe_lines = [html.escape(line) for line in lines]

    message = (
        f"🎯 <b>post #{post_number}</b>  "
        f"🕐 <b>{time_text}</b>  "
        f"📅 <b>{date_text}</b>\n\n"
        f"<pre>" + "\n".join(safe_lines) + "</pre>\n\n"
        f"⚡ <b>Fresh configs drop every 30 minutes — stay tuned!</b>\n\n"
        f"{html.escape(POST_NAME.upper())}"
    )
    return message


def telegram_utf16_length(text: str) -> int:
    return len(text.encode("utf-16-le")) // 2


# ==================================================
# ارسال پیام به تلگرام
# ==================================================

def send_telegram(message: str) -> bool:
    url = f"https://api.telegram.org/bot{TOKEN}/sendMessage"

    payload = {
        "chat_id": CHANNEL,
        "text": message,
        "parse_mode": "HTML",
        "disable_web_page_preview": True,
    }

    msg_len = telegram_utf16_length(message)
    if msg_len > 4096:
        print(f"❌ طول پیام ({msg_len} کاراکتر UTF-16) از محدودیت ۴۰۹۶ تلگرام بیشتر است.")
        return False

    for attempt in range(1, MAX_RETRIES + 1):
        try:
            print(f"📤 تلاش ارسال شماره {attempt} از {MAX_RETRIES}")
            response = requests.post(url, json=payload, timeout=REQUEST_TIMEOUT)

            try:
                result = response.json()
            except ValueError:
                print("❌ پاسخ تلگرام قابل خواندن نیست (JSON نامعتبر).")
                result = {}

            if response.status_code == 200 and result.get("ok"):
                print("✅ پیام با موفقیت ارسال شد.")
                return True

            error_description = result.get("description", response.text[:300])
            print(f"❌ خطای تلگرام (کد {response.status_code}): {error_description}")

            if response.status_code == 429:
                retry_after = result.get("parameters", {}).get("retry_after", 10)
                if attempt < MAX_RETRIES:
                    wait_time = min(max(int(retry_after), 1), 120)
                    print(f"⏳ محدودیت نرخ تلگرام؛ انتظار {wait_time} ثانیه...")
                    time.sleep(wait_time)
                    continue

            elif response.status_code >= 500:
                if attempt < MAX_RETRIES:
                    print("⏳ خطای سمت سرور تلگرام؛ ۵ ثانیه انتظار...")
                    time.sleep(5)
                    continue

            return False

        except requests.exceptions.RequestException as error:
            print(f"⚠️ خطای ارتباطی: {error}")
            if attempt < MAX_RETRIES:
                print("⏳ ۵ ثانیه انتظار...")
                time.sleep(5)

        except Exception as error:
            print(f"❌ خطای غیرمنتظره در ارسال: {error}")
            return False

    print("❌ تمام تلاش‌ها ناموفق بودند.")
    return False


# ==================================================
# اجرای اصلی ربات
# ==================================================

def main() -> None:
    print("\n🔍 بررسی فایل‌ها...")

    last_line = read_last_line()
    all_lines = read_configs()
    total_lines = len(all_lines)

    if total_lines == 0:
        print("⚠️ هیچ کانفیگی در فایل یافت نشد. کاری برای ارسال نیست.")
        return

    print(f"📌 آخرین موقعیت ارسال: {last_line}")
    print(f"📄 کل کانفیگ‌ها: {total_lines}")

    if last_line > total_lines:
        print("⚠️ شمارنده از تعداد کل کانفیگ‌ها بیشتر است (احتمالاً فایل کوتاه‌تر شده).")
        last_line = 0
        save_last_line(0)

    if last_line == total_lines:
        if LOOP_CONFIGS:
            print("🔄 به انتهای لیست رسیدیم؛ بازگشت به ابتدای لیست (0).")
            last_line = 0
        else:
            print("🎉 تمام کانفیگ‌ها ارسال شده‌اند و LOOP_CONFIGS غیرفعال است.")
            return

    end_line = min(last_line + MAX_LINES, total_lines)
    selected_lines = all_lines[last_line:end_line]

    print(f"\n📦 تعداد کانفیگ‌های انتخاب شده: {len(selected_lines)}")

    processed_lines = []
    for index, original_link in enumerate(selected_lines, start=last_line):
        print(f"\n🔧 پردازش کانفیگ شماره {index + 1}")
        fixed_link = fix_and_modify_link(original_link, index)
        processed_lines.append(fixed_link)

    post_number = (last_line // MAX_LINES) + 1
    message = build_message(processed_lines, post_number)

    # اگر طول پیام زیاد بود، تعداد کانفیگ‌های این پست را کم می‌کنیم تا جا شود
    while len(processed_lines) > 1 and telegram_utf16_length(message) > 4096:
        print("⚠️ پیام طولانی شد؛ یک کانفیگ از این دسته به پست بعدی منتقل می‌شود.")
        processed_lines.pop()
        message = build_message(processed_lines, post_number)

    print("\n📤 آماده ارسال به تلگرام...")
    success = send_telegram(message)

    if not success:
        print("\n⛔ ارسال ناموفق بود. شمارنده تغییر نکرد.")
        sys.exit(1)

    new_position = last_line + len(processed_lines)
    save_last_line(new_position)

    print("\n" + "=" * 50)
    print("🎉 عملیات با موفقیت انجام شد.")
    print(f"📨 شماره پست: {post_number}")
    print(f"📦 تعداد ارسال شده: {len(processed_lines)}")
    print(f"📍 موقعیت جدید: {new_position}")
    print("=" * 50)


if __name__ == "__main__":
    try:
        main()
    except Exception as error:
        print(f"\n❌ توقف برنامه: {error}")
        sys.exit(1)
