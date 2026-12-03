#!/usr/bin/env python3
import os
import requests
import base64
import json
from datetime import datetime, timedelta
import jdatetime
import urllib.parse
import re
import time

print("🤖 شروع ربات - تغییر و تعمیر لینک‌ها")

# خواندن تنظیمات
TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
CHANNEL = os.environ.get("TELEGRAM_CHANNEL_ID", "")

if not TOKEN or not CHANNEL:
    print("❌ توکن یا آیدی کانال تنظیم نشده!")
    exit(1)

print("✅ تنظیمات OK")

# خواندن موقعیت
try:
    with open('last_line.txt', 'r') as f:
        last_line = int(f.read().strip())
except Exception as e:
    print(f"⚠️ خطا در خواندن last_line.txt: {e}")
    last_line = 0

print(f"📌 آخرین خط ارسال شده: {last_line}")

# خواندن متن‌ها
try:
    with open('texts.txt', 'r', encoding='utf-8') as f:
        all_lines = [line.strip() for line in f if line.strip()]
except Exception as e:
    print(f"❌ خطا در خواندن texts.txt: {e}")
    exit(1)

print(f"📄 تعداد کل خطوط: {len(all_lines)}")

if last_line >= len(all_lines):
    print("🎉 تمام خطوط ارسال شده‌اند!")
    exit(0)

# انتخاب ۳ خط جدید
raw_lines = []
for i in range(3):
    line_num = last_line + i
    if line_num < len(all_lines):
        raw_lines.append(all_lines[line_num])

if not raw_lines:
    print("❌ هیچ خطی برای ارسال نیست!")
    exit(0)

# ==================== پرچم‌های چرخشی ====================
flags = [
    "🇨🇭", "🇺🇸", "🇬🇧", "🇩🇪", "🇨🇦", "🇫🇷", "🇮🇹", "🇯🇵",
    "🇰🇷", "🇸🇪", "🇳🇱", "🇦🇺", "🇳🇿", "🇸🇬", "🇹🇷", "🇷🇺",
    "🇧🇷", "🇮🇳", "🇨🇳", "🇪🇸", "🇵🇹", "🇬🇷", "🇫🇮", "🇳🇴",
    "🇩🇰", "🇦🇹", "🇧🇪", "🇮🇪", "🇵🇱", "🇨🇿", "🇭🇺", "🇷🇴",
    "🇺🇦", "🇮🇱", "🇦🇪", "🇸🇦", "🇿🇦", "🇲🇽", "🇦🇷", "🇨🇱"
]

def fix_and_modify_link(original_link, link_number):
    flag_index = link_number % len(flags)
    flag = flags[flag_index]
    new_name = f"{flag}  @v2reyonline ✓هر ۳۰ دقیقه آپدیت"
    encoded_name = urllib.parse.quote(new_name)

    if original_link.startswith('ss://'):
        if 'security=reality' in original_link:
            try:
                base_part = original_link.split('?')[0].replace('ss://', '')
                query_part = original_link.split('?')[1].split('#')[0] if '?' in original_link else ""
                
                if '@' in base_part:
                    uuid, address = base_part.split('@', 1)
                else:
                    return original_link 

                params = urllib.parse.parse_qs(query_part)
                sni = params.get('sni', [''])[0]
                pbk = params.get('pbk', [''])[0]
                sid = params.get('sid', [''])[0]
                fp = params.get('fp', ['firefox'])[0]
                type_val = params.get('type', ['grpc'])[0]
                service_name = params.get('serviceName', [''])[0]
                mode = params.get('mode', ['gun'])[0]
                host = params.get('host', [sni])[0]

                vless_url = f"vless://{uuid}@{address}?security=reality&sni={sni}&pbk={pbk}&sid={sid}&fp={fp}&type={type_val}"
                if service_name: vless_url += f"&serviceName={service_name}"
                if mode and type_val == 'grpc': vless_url += f"&mode={mode}"
                if host: vless_url += f"&host={host}"
                vless_url += f"#{encoded_name}"
                print(f"   🛠️ لینک ss تبدیل به vless شد.")
                return vless_url
            except Exception as e:
                print(f"   ❌ خطا در تعمیر: {e}")
                return original_link
        else:
            base_link = original_link.split('#')[0]
            return f"{base_link}#{encoded_name}"
    elif original_link.startswith(('vless://', 'trojan://')):
        base_link = original_link.split('#')[0]
        return f"{base_link}#{encoded_name}"
    elif original_link.startswith('vmess://'):
        try:
            base64_str = original_link.replace('vmess://', '')
            decoded = base64.b64decode(base64_str).decode('utf-8')
            config = json.loads(decoded)
            config['ps'] = new_name
            new_json = json.dumps(config, separators=(',', ':'))
            return f"vmess://{base64.b64encode(new_json.encode()).decode()}"
        except:
            return original_link
    else:
        return original_link

# ==================== پردازش ====================
lines_to_send = []
for i, original_link in enumerate(raw_lines):
    modified_link = fix_and_modify_link(original_link, last_line + i)
    lines_to_send.append(modified_link)

# ساخت پیام
post_number = (last_line // 3) + 1
utc_now = datetime.utcnow()
iran_time = utc_now + timedelta(hours=3, minutes=30)
shamsi_date = jdatetime.datetime.fromgregorian(
    year=iran_time.year, month=iran_time.month, day=iran_time.day,
    hour=iran_time.hour, minute=iran_time.minute
)

message = f"🎯<b> post #{post_number}</b>  🕐<b>{shamsi_date.strftime('%H:%M')}</b>  📅<b>{shamsi_date.strftime('%Y/%m/%d')}</b>\n\n"
message += f"<pre>{chr(10).join(lines_to_send)}</pre>\n\n"
message += "🔄 هر ۳۰ دقیقه پست جدید\n\n"
message += "@V2REYONLINE"

# ==================== ارسال با سیستم تلاش مجدد ====================
url = f"https://api.telegram.org/bot{TOKEN}/sendMessage"
payload = {
    'chat_id': CHANNEL,
    'text': message,
    'parse_mode': 'HTML',
    'disable_web_page_preview': True,
}

max_retries = 3
for attempt in range(max_retries):
    try:
        print(f"📤 تلاش {attempt + 1} برای ارسال به تلگرام...")
        # افزایش تایم‌اوت به ۳۰ ثانیه
        response = requests.post(url, json=payload, timeout=30)
        result = response.json()
        
        if result.get('ok'):
            new_last = last_line + len(lines_to_send)
            with open('last_line.txt', 'w') as f:
                f.write(str(new_last))
            
            print(f"✅ پست #{post_number} با موفقیت ارسال شد.")
            print(f"📍 موقعیت جدید: {new_last}")
            break  # خروج از حلقه تلاش
        else:
            print(f"❌ خطای تلگرام: {result.get('description')}")
            break # اگر خطای منطقی بود (مثل ادمین نبودن)، تلاش مجدد بی‌فایده است
    except requests.exceptions.RequestException as e:
        print(f"⚠️ تلاش {attempt + 1} شکست خورد (خطای شبکه): {e}")
        if attempt < max_retries - 1:
            print("⏳ ۵ ثانیه صبر و تلاش مجدد...")
            time.sleep(5)
        else:
            print("❌ هر ۳ تلاش شکست خورد. سرورهای گیت‌هاب به تلگرام دسترسی ندارند.")
