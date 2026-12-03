#!/usr/bin/env python3
import os
import requests
import base64
import json
from datetime import datetime, timedelta
import jdatetime
import urllib.parse
import re

print("🤖 شروع ربات - تغییر و تعمیر لینک‌ها در حافظه")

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
except:
    last_line = 0

print(f"📌 آخرین خط ارسال شده: {last_line}")

# خواندن متن‌ها
try:
    with open('texts.txt', 'r', encoding='utf-8') as f:
        all_lines = [line.strip() for line in f if line.strip()]
except FileNotFoundError:
    print("❌ فایل texts.txt پیدا نشد!")
    exit(1)

print(f"📄 تعداد کل خطوط: {len(all_lines)}")

# اگر تمام شده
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

print(f"📤 دریافت {len(raw_lines)} خط خام...")

# ==================== پرچم‌های چرخشی ====================
flags = [
    "🇨🇭", "🇺🇸", "🇬🇧", "🇩🇪", "🇨🇦", "🇫🇷", "🇮🇹", "🇯🇵",
    "🇰🇷", "🇸🇪", "🇳🇱", "🇦🇺", "🇳🇿", "🇸🇬", "🇹🇷", "🇷🇺",
    "🇧🇷", "🇮🇳", "🇨🇳", "🇪🇸", "🇵🇹", "🇬🇷", "🇫🇮", "🇳🇴",
    "🇩🇰", "🇦🇹", "🇧🇪", "🇮🇪", "🇵🇱", "🇨🇿", "🇭🇺", "🇷🇴",
    "🇺🇦", "🇮🇱", "🇦🇪", "🇸🇦", "🇿🇦", "🇲🇽", "🇦🇷", "🇨🇱"
]

# ==================== اصلاح و تعمیر لینک ====================
def fix_and_modify_link(original_link, link_number):
    """
    لینک‌های خراب را تعمیر و نام آن‌ها را تغییر می‌دهد.
    """
    flag_index = link_number % len(flags)
    flag = flags[flag_index]
    new_name = f"{flag}  @v2reyonline ✓هر ۳۰ دقیقه آپدیت"
    encoded_name = urllib.parse.quote(new_name)

    # 1. تعمیر لینک‌های ss:// که اشتباهاً پارامترهای Reality دارند
    if original_link.startswith('ss://'):
        if 'security=reality' in original_link:
            try:
                # جدا کردن بخش‌های مختلف لینک
                base_part = original_link.split('?')[0].replace('ss://', '')
                query_part = original_link.split('?')[1].split('#')[0] if '?' in original_link else ""
                
                # استخراج ID و آدرس
                if '@' in base_part:
                    uuid, address = base_part.split('@', 1)
                else:
                    # اگر فرمت Base64 قدیمی باشد (نادر است)
                    return original_link 

                # استخراج پارامترها
                params = urllib.parse.parse_qs(query_part)
                sni = params.get('sni', [''])[0]
                pbk = params.get('pbk', [''])[0]
                sid = params.get('sid', [''])[0]
                fp = params.get('fp', ['firefox'])[0]
                type_val = params.get('type', ['grpc'])[0]
                service_name = params.get('serviceName', [''])[0]
                mode = params.get('mode', ['gun'])[0]
                host = params.get('host', [sni])[0]

                # ساخت لینک استاندارد VLESS
                vless_url = f"vless://{uuid}@{address}?security=reality&sni={sni}&pbk={pbk}&sid={sid}&fp={fp}&type={type_val}"
                
                if service_name:
                    vless_url += f"&serviceName={service_name}"
                if mode and type_val == 'grpc':
                    vless_url += f"&mode={mode}"
                if host:
                    vless_url += f"&host={host}"
                    
                vless_url += f"#{encoded_name}"
                print(f"   🛠️ لینک ss خراب به vless استاندارد تبدیل شد.")
                return vless_url
            except Exception as e:
                print(f"   ❌ خطا در تعمیر لینک ss: {e}")
                return original_link
        else:
            # لینک ss سالم است، فقط نامش را عوض کن
            base_link = original_link.split('#')[0]
            return f"{base_link}#{encoded_name}"

    # 2. لینک‌های vless و trojan
    elif original_link.startswith(('vless://', 'trojan://')):
        base_link = original_link.split('#')[0]
        print(f"   🔄 تغییر نام در vless/trojan")
        return f"{base_link}#{encoded_name}"
    
    # 3. لینک‌های vmess
    elif original_link.startswith('vmess://'):
        try:
            base64_str = original_link.replace('vmess://', '')
            decoded = base64.b64decode(base64_str).decode('utf-8')
            config = json.loads(decoded)
            config['ps'] = new_name
            new_json = json.dumps(config, separators=(',', ':'))
            new_base64 = base64.b64encode(new_json.encode()).decode()
            print(f"   🔄 تغییر نام در vmess")
            return f"vmess://{new_base64}"
        except:
            print(f"   ❌ خطا در پردازش vmess")
            return original_link
    
    # 4. سایر لینک‌ها
    else:
        print(f"   ⚠️ نوع لینک ناشناخته")
        return original_link

# ==================== پردازش و ارسال ====================
lines_to_send = []
print("\n🔧 در حال پردازش لینک‌ها:")
for i, original_link in enumerate(raw_lines):
    print(f"\nلینک {i+1}: {original_link[:50]}...")
    
    modified_link = fix_and_modify_link(original_link, last_line + i)
    lines_to_send.append(modified_link)
    
    # نمایش خروجی برای دیباگ
    if modified_link.startswith('vless://') and original_link.startswith('ss://'):
        print(f"   📱 تبدیل شد به VLESS و در V2Ray کار خواهد کرد.")
    elif '#' in modified_link:
        try:
            name_part = modified_link.split('#', 1)[1]
            print(f"   📱 در V2Ray: {urllib.parse.unquote(name_part)}")
        except:
            pass

# ساخت پیام
post_number = (last_line // 3) + 1
utc_now = datetime.utcnow()
iran_time = utc_now + timedelta(hours=3, minutes=30)
shamsi_date = jdatetime.datetime.fromgregorian(
    year=iran_time.year, month=iran_time.month, day=iran_time.day,
    hour=iran_time.hour, minute=iran_time.minute
)

animated_emojis = ["🎯", "🚀", "⚡", "🔑", "🌊", "✨", "🎉", "🔥", "💫", "🌟"]
static_emojis = ["🕐", "🕑", "🕒", "🕓", "🕔", "🕕", "🕖", "🕗", "🕘", "🕙"]

main_emoji = animated_emojis[post_number % len(animated_emojis)]
hour_index = shamsi_date.hour % 12
time_emoji = static_emojis[hour_index]

message = f"{main_emoji}<b> post #{post_number}</b>  {time_emoji}<b>{shamsi_date.strftime('%H:%M')}</b>  📅<b>{shamsi_date.strftime('%Y/%m/%d')}</b>\n\n"
message += f"<pre>{chr(10).join(lines_to_send)}</pre>\n\n"
message += "🔄 هر ۳۰ دقیقه پست جدید\n\n"
message += "@V2REYONLINE"

# ارسال به تلگرام
url = f"https://api.telegram.org/bot{TOKEN}/sendMessage"
payload = {
    'chat_id': CHANNEL,
    'text': message,
    'parse_mode': 'HTML',
    'disable_web_page_preview': True,
}

try:
    response = requests.post(url, json=payload, timeout=10)
    result = response.json()
    
    if result.get('ok'):
        new_last = last_line + len(lines_to_send)
        with open('last_line.txt', 'w') as f:
            f.write(str(new_last))
        
        print(f"\n✅ پست #{post_number} با موفقیت ارسال شد.")
        print(f"📍 موقعیت جدید: {new_last}")
    else:
        print(f"❌ خطای تلگرام: {result.get('description')}")
        
except Exception as e:
    print(f"❌ مشکل اتصال به تلگرام: {e}")
