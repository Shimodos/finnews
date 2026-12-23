import json
from pathlib import Path

import httpx

API = "https://api.telegram.org/bot{token}/{method}"
LIMIT = 4096


def split_message(text: str, limit: int = LIMIT) -> list[str]:
    """Режет текст на части не длиннее limit, по возможности по границам абзацев."""
    parts: list[str] = []
    while len(text) > limit:
        cut = text.rfind("\n\n", 0, limit)
        if cut <= 0:
            cut = text.rfind("\n", 0, limit)
        if cut <= 0:
            cut = limit
        parts.append(text[:cut].rstrip())
        text = text[cut:].lstrip()
    if text:
        parts.append(text)
    return parts


def send(token: str, chat_id: str, text: str) -> None:
    with httpx.Client(timeout=20) as client:
        for part in split_message(text):
            resp = client.post(
                API.format(token=token, method="sendMessage"),
                json={"chat_id": chat_id, "text": part, "disable_web_page_preview": True},
            )
            resp.raise_for_status()


def send_photo(
    token: str, chat_id: str, photo: Path, caption: str, *,
    button: tuple[str, str] | None = None, client: httpx.Client | None = None,
) -> None:
    """Картинка с подписью (HTML, до 1024 знаков) и, если задана, кнопкой-ссылкой (текст, адрес)."""
    data = {"chat_id": chat_id, "caption": caption, "parse_mode": "HTML"}
    if button:
        data["reply_markup"] = json.dumps({"inline_keyboard": [[{"text": button[0], "url": button[1]}]]})
    own = client is None
    client = client or httpx.Client(timeout=60)
    try:
        with open(photo, "rb") as file:
            resp = client.post(
                API.format(token=token, method="sendPhoto"), data=data, files={"photo": (Path(photo).name, file)},
            )
    finally:
        if own:
            client.close()
    if resp.status_code != 200:
        # Сообщение об ошибке от httpx содержит адрес запроса с токеном — в журнал его не пускаем.
        try:
            reason = resp.json().get("description", "")
        except ValueError:
            reason = ""
        raise RuntimeError(f"Telegram не принял пост ({resp.status_code}): {reason}")


def send_video(
    token: str, chat_id: str, video: Path, caption: str, *,
    html: bool = False, button: tuple[str, str] | None = None, client: httpx.Client | None = None,
) -> None:
    """Вертикальное видео с подписью (до 1024 знаков; html — с разметкой) и, если задана, кнопкой-ссылкой.

    Предел Telegram для ботов — 50 МБ.
    """
    data = {"chat_id": chat_id, "caption": caption, "width": "1080", "height": "1920", "supports_streaming": "true"}
    if html:
        data["parse_mode"] = "HTML"
    if button:
        data["reply_markup"] = json.dumps({"inline_keyboard": [[{"text": button[0], "url": button[1]}]]})
    own = client is None
    client = client or httpx.Client(timeout=120)
    try:
        with open(video, "rb") as file:
            resp = client.post(
                API.format(token=token, method="sendVideo"), data=data, files={"video": (Path(video).name, file)},
            )
    finally:
        if own:
            client.close()
    if resp.status_code != 200:
        try:
            reason = resp.json().get("description", "")
        except ValueError:
            reason = ""
        raise RuntimeError(f"Telegram не принял ролик ({resp.status_code}): {reason}")


def find_chat_ids(token: str) -> list[tuple[str, str]]:
    """Возвращает [(chat_id, имя)] из последних сообщений, отправленных боту."""
    resp = httpx.get(API.format(token=token, method="getUpdates"), timeout=20)
    resp.raise_for_status()
    seen: dict[str, str] = {}
    for update in resp.json().get("result", []):
        chat = (update.get("message") or {}).get("chat")
        if chat:
            name = chat.get("username") or chat.get("title") or chat.get("first_name") or ""
            seen[str(chat["id"])] = name
    return list(seen.items())
