
import requests
from .config import settings

def send(message):
    if not settings.telegram_bot_token or not settings.telegram_chat_id:
        print("Telegram não configurado. Alerta:\n" + message)
        return

    url = (
        "https://api.telegram.org/bot"
        + settings.telegram_bot_token
        + "/sendMessage"
    )

    try:
        response = requests.post(
            url,
            json={
                "chat_id": settings.telegram_chat_id.strip(),
                "text": message,
                "disable_web_page_preview": True,
            },
            timeout=20,
        )

        try:
            result = response.json()
        except ValueError:
            result = {}

        if not response.ok or not result.get("ok"):
            description = result.get("description", response.text)
            raise RuntimeError(
                f"Telegram API error ({response.status_code}): {description}"
            )

    except requests.RequestException as exc:
        raise RuntimeError(
            f"Falha de comunicação com Telegram: {type(exc).__name__}"
        ) from None
