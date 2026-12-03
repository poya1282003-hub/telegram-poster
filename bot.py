
#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import os
import sys
import json
import time
import base64
import requests
import urllib.parse
import html
import jdatetime

from datetime import datetime
from zoneinfo import ZoneInfo


# ==================================================
# تنظیمات اصلی
# ==================================================

print("=" * 50)
print("🤖 شروع ربات ارسال کانفیگ")
print("=" * 50)

TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
CHANNEL = os.environ.get("TELEGRAM_CHANNEL_ID", "").strip()

STATE_FILE = "last_line.txt"

MAX_LINES = 3
MAX_RETRIES = 3
REQUEST_TIMEOUT = 30

POST_NAME = "@v2reyonline"
UPDATE_TEXT = "✓ هر ۳۰ دقیقه آپدیت"

TEHRAN_TIMEZONE = ZoneInfo("Asia/Tehran")


# ==================================================
# بررسی تنظیمات
# ==================================================

if not TOKEN or not CHANNEL:
    print("❌ توکن یا آیدی کانال تنظیم نشده است!")
    sys.exit(1)

print("✅ تنظیمات تلگرام صحیح است.")


# ==================================================
# پرچم‌های چرخشی
# ==================================================

FLAGS = [
    "🇨🇭", "🇺🇸", "🇬🇧", "🇩🇪", "🇨🇦", "🇫🇷",
    "🇮🇹", "🇯🇵", "🇰🇷", "🇸🇪", "🇳🇱", "🇦🇺",
    "🇳🇿", "🇸🇬", "🇹🇷", "🇷🇺", "🇧🇷", "🇮🇳",
    "🇨🇳", "🇪🇸", "🇵🇹", "🇬🇷", "🇫🇮", "🇳🇴",
    "🇩🇰", "🇦🇹", "🇧🇪", "🇮🇪", "🇵🇱", "🇨🇿",
    "🇭🇺", "🇷🇴", "🇺🇦", "🇮🇱", "🇦🇪", "🇸🇦",
    "🇿🇦", "🇲🇽", "🇦🇷", "🇨🇱"
]


# ==================================================
# خواندن شماره آخرین کانفیگ ارسال شده
# ==================================================

def read_last_line():

    try:
        with open(STATE_FILE, "r", encoding="utf-8") as file:
            content = file.read().strip()

        if not content:
            return 0

        number = int(content)

        if number < 0:
            raise ValueError("شماره منفی است")

        return number

    except FileNotFoundError:
        print("⚠️ فایل last_line.txt وجود ندارد.")
        print("📌 شروع از کانفیگ اول.")
        return 0

    except Exception as error:
        print(f"❌ خطا در خواندن شمارنده: {error}")
        raise


# ==================================================
# ذخیره امن شمارنده
# ==================================================

def save_last_line(number):

    temporary_file = STATE_FILE + ".tmp"

    try:
        with open(temporary_file, "w", encoding="utf-8") as file:
            file.write(str(number))
            file.flush()
            os.fsync(file.fileno())

        os.replace(temporary_file, STATE_FILE)

        print(f"💾 شمارنده جدید ذخیره شد: {number}")

    except Exception:
        if os.path.exists(temporary_file):
            os.remove(temporary_file)
        raise


# ==================================================
# خواندن کانفیگ‌ها
# ==================================================

def read_configs():

    try:
        with open("texts.txt", "r", encoding="utf-8-sig") as file:
            lines = [
                line.strip()
                for line in file
                if line.strip()
            ]

        print(f"📄 تعداد کانفیگ‌ها: {len(lines)}")

        return lines

    except FileNotFoundError:
        print("❌ فایل texts.txt پیدا نشد!")
        raise

    except Exception as error:
        print(f"❌ خطا در خواندن کانفیگ‌ها: {error}")
        raise


# ==================================================
# ساخت نام جدید برای کانفیگ
# ==================================================

def make_new_name(link_number):

    flag = FLAGS[link_number % len(FLAGS)]

    return f"{flag}  {POST_NAME} {UPDATE_TEXT}"


# ==================================================
# اصلاح لینک VMESS
# ==================================================

def fix_vmess(link, link_number):

    try:

        prefix = "vmess://"
        encoded_data = link[len(prefix):].strip()

        # حذف احتمالی بخش اضافی
        encoded_data = encoded_data.split("#", 1)[0]

        padding = "=" * (-len(encoded_data) % 4)

        decoded = base64.urlsafe_b64decode(
            encoded_data + padding
        )

        config = json.loads(decoded.decode("utf-8"))

        if not isinstance(config, dict):
            return link

        config["ps"] = make_new_name(link_number)

        new_json = json.dumps(
            config,
            ensure_ascii=False,
            separators=(",", ":")
        )

        new_encoded = base64.b64encode(
            new_json.encode("utf-8")
        ).decode("ascii")

        print("   ✅ VMESS اصلاح شد.")

        return prefix + new_encoded

    except Exception as error:

        print(f"   ⚠️ خطا در پردازش VMESS: {error}")

        return link


# ==================================================
# اصلاح نام لینک‌های معمولی
# ==================================================

def fix_standard_link(link, link_number):

    try:

        parsed = urllib.parse.urlsplit(link)

        new_name = make_new_name(link_number)

        new_fragment = urllib.parse.quote(
            new_name,
            safe=""
        )

        fixed_link = urllib.parse.urlunsplit((
            parsed.scheme,
            parsed.netloc,
            parsed.path,
            parsed.query,
            new_fragment
        ))

        return fixed_link

    except Exception as error:

        print(f"   ⚠️ خطا در اصلاح نام لینک: {error}")

        return link


# ==================================================
# پردازش همه پروتکل‌ها
# ==================================================

def fix_and_modify_link(original_link, link_number):

    original_link = original_link.strip()

    if not original_link:
        return original_link

    lower_link = original_link.lower()

    if lower_link.startswith("vmess://"):

        return fix_vmess(
            original_link,
            link_number
        )

    elif lower_link.startswith((
        "vless://",
        "trojan://",
        "ss://"
    )):

        return fix_standard_link(
            original_link,
            link_number
        )

    else:

        print("   ⚠️ پروتکل ناشناخته؛ لینک بدون تغییر باقی ماند.")

        return original_link


# ==================================================
# تاریخ و ساعت شمسی
# ==================================================

def get_shamsi_datetime():

    now = datetime.now(TEHRAN_TIMEZONE)

    shamsi = jdatetime.datetime.fromgregorian(
        datetime=now
    )

    return shamsi


# ==================================================
# ساخت پیام تلگرام
# ==================================================

def build_message(lines, post_number):

    shamsi = get_shamsi_datetime()

    date_text = shamsi.strftime("%Y/%m/%d")
    time_text = shamsi.strftime("%H:%M")

    safe_lines = [
        html.escape(line)
        for line in lines
    ]

    message = (
        f"🎯 <b>post #{post_number}</b>  "
        f"🕐 <b>{time_text}</b>  "
        f"📅 <b>{date_text}</b>\n\n"
    )

    message += (
        "<pre>"
        + "\n".join(safe_lines)
        + "</pre>\n\n"
    )

    message += (
        "🔄 هر ۳۰ دقیقه پست جدید\n\n"
        "@V2REYONLINE"
    )

    return message


# ==================================================
# ارسال پیام به تلگرام
# ==================================================

def send_telegram(message):

    url = f"https://api.telegram.org/bot{TOKEN}/sendMessage"

    payload = {
        "chat_id": CHANNEL,
        "text": message,
        "parse_mode": "HTML",
        "disable_web_page_preview": True
    }

    # محدودیت تلگرام بر اساس واحد UTF-16
    message_length = len(
        message.encode("utf-16-le")
    ) // 2

    if message_length > 4096:

        print("❌ طول پیام از محدودیت تلگرام بیشتر است.")
        return False

    for attempt in range(1, MAX_RETRIES + 1):

        try:

            print(
                f"📤 تلاش ارسال شماره {attempt} "
                f"از {MAX_RETRIES}"
            )

            response = requests.post(
                url,
                json=payload,
                timeout=REQUEST_TIMEOUT
            )

            try:
                result = response.json()

            except ValueError:
                print("❌ پاسخ تلگرام قابل خواندن نیست.")
                result = {}

            if response.status_code == 200 and result.get("ok"):

                print("✅ پیام با موفقیت ارسال شد.")

                return True

            error_description = result.get(
                "description",
                response.text[:300]
            )

            print(
                f"❌ خطای تلگرام: {error_description}"
            )

            if response.status_code == 429:

                retry_after = result.get(
                    "parameters", {}
                ).get("retry_after", 10)

                if attempt < MAX_RETRIES:

                    wait_time = min(
                        max(int(retry_after), 1),
                        120
                    )

                    print(
                        f"⏳ انتظار {wait_time} ثانیه"
                    )

                    time.sleep(wait_time)
                    continue

            elif response.status_code >= 500:

                if attempt < MAX_RETRIES:
                    time.sleep(5)
                    continue

            return False

        except requests.exceptions.RequestException as error:

            print(f"⚠️ خطای ارتباطی: {error}")

            if attempt < MAX_RETRIES:

                print("⏳ ۵ ثانیه انتظار...")
                time.sleep(5)

        except Exception as error:

            print(f"❌ خطای غیرمنتظره: {error}")
            return False

    print("❌ تمام تلاش‌ها ناموفق بودند.")

    return False


# ==================================================
# اجرای اصلی ربات
# ==================================================

def main():

    print("\n🔍 بررسی فایل‌ها...")

    last_line = read_last_line()

    all_lines = read_configs()

    total_lines = len(all_lines)

    print(f"📌 آخرین موقعیت ارسال: {last_line}")
    print(f"📄 کل کانفیگ‌ها: {total_lines}")

    if last_line > total_lines:

        print("❌ شمارنده از تعداد کانفیگ‌ها بیشتر است.")
        print("⛔ برای جلوگیری از ارسال اشتباه، برنامه متوقف شد.")

        sys.exit(1)

    if last_line == total_lines:

        print("🎉 تمام کانفیگ‌ها ارسال شده‌اند.")

        return

    # انتخاب حداکثر سه کانفیگ جدید

    end_line = min(
        last_line + MAX_LINES,
        total_lines
    )

    selected_lines = all_lines[last_line:end_line]

    print(
        f"\n📦 تعداد کانفیگ‌های انتخاب شده: "
        f"{len(selected_lines)}"
    )

    # اصلاح لینک‌ها

    processed_lines = []

    for index, original_link in enumerate(
        selected_lines,
        start=last_line
    ):

        print(f"\n🔧 پردازش کانفیگ شماره {index + 1}")

        fixed_link = fix_and_modify_link(
            original_link,
            index
        )

        processed_lines.append(fixed_link)

    # شماره پست

    post_number = (last_line // MAX_LINES) + 1

    # ساخت پیام

    message = build_message(
        processed_lines,
        post_number
    )

    print("\n📤 آماده ارسال به تلگرام...")

    # ارسال پیام

    success = send_telegram(message)

    if not success:

        print("\n⛔ ارسال ناموفق بود.")
        print("📌 شمارنده تغییر نکرد.")
        sys.exit(1)

    # فقط بعد از ارسال موفق شمارنده تغییر می‌کند

    new_position = last_line + len(processed_lines)

    save_last_line(new_position)

    print("\n" + "=" * 50)
    print("🎉 عملیات با موفقیت انجام شد.")
    print(f"📨 شماره پست: {post_number}")
    print(f"📦 تعداد ارسال شده: {len(processed_lines)}")
    print(f"📍 موقعیت جدید: {new_position}")
    print("=" * 50)


# ==================================================
# شروع برنامه
# ==================================================

if __name__ == "__main__":

    try:

        main()

    except Exception as error:

        print(f"\n❌ توقف برنامه: {error}")

        sys.exit(1)
