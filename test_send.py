import os
import requests

# دریافت مقادیر از Secrets گیت‌هاب
TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN")
CHANNEL = os.environ.get("TELEGRAM_CHANNEL_ID")

print(f"🤖 تست ارسال به کانال: {CHANNEL}")

# ارسال یک پیام ساده متنی
url = f"https://api.telegram.org/bot{TOKEN}/sendMessage"
payload = {
    "chat_id": CHANNEL,
    "text": "✅ **تست موفقیت‌آمیز بود!** ربات به درستی به کانال متصل است."
}

try:
    response = requests.post(url, json=payload, timeout=20)
    print("پاسخ سرور تلگرام:", response.text)
except Exception as e:
    print(f"❌ خطای شبکه: {e}")
