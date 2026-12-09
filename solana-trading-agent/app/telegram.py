import requests
from .config import settings

def send(text):
    if not settings.telegram_bot_token or not settings.telegram_chat_id:
        print("Telegram não configurado; alerta no log:\n" + text)
        return
    url = f"https://api.telegram.org/bot{settings.telegram_bot_token}/sendMessage"
    response = requests.post(url, json={
        "chat_id": settings.telegram_chat_id,
        "text": text,
        "disable_web_page_preview": True,
    }, timeout=20)
    response.raise_for_status()
