import os
import requests

TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
CHANNEL = os.environ.get("TELEGRAM_CHANNEL_ID", "")

print(f"در حال تست با این توکن: {TOKEN[:10]}... و کانال: {CHANNEL}")

url = f"https://api.telegram.org/bot{TOKEN}/sendMessage"
payload = {
    "chat_id": CHANNEL,
    "text": "✅ تست نهایی: این پیام از گیت‌هاب به تلگرام ارسال شد."
}

response = requests.post(url, json=payload)
print("پاسخ تلگرام:", response.text)
