"""Посты для канала в Telegram: картинка из набора карточек, подпись к ней и кнопка на сайт.

Картинки отдельно не рисуются — берутся те, что собрала команда cards.
"""

import re
from datetime import datetime
from html import escape
from pathlib import Path

from .cards import NAMES, POST_ROWS, TEXT, _clip, _first, _headline, _pct, _topic
from .site import LANGS, UI

CAPTION = 1024  # предел подписи к картинке в Telegram
KINDS = ("main", "term", "markets")
BUTTON = ("Читать на сайте", "Читати на сайті", "Read on the site")
CARD = {"main": "cover", "term": "term", "markets": "markets"}  # какая карточка идёт к какому посту
# Когда пост выходит, часы UTC: главное — с утренней сборкой, термин — с дневной, рынки — со
# сборкой после закрытия биржи США. Окно шире одной сборки: запуск по расписанию на GitHub
# может опоздать.
HOURS = {"main": range(5, 12), "term": range(12, 16), "markets": range(21, 24)}


def due(now: datetime, sent: dict[str, str]) -> list[str]:
    """Посты, которым пора выйти: время подошло, а сегодня (по UTC) такой ещё не выходил.

    sent — {пост: день последней отправки}. В выходные биржи закрыты — поста о рынках нет.
    """
    today = now.date().isoformat()
    return [
        kind for kind in KINDS
        if now.hour in HOURS[kind] and sent.get(kind) != today and (kind != "markets" or now.weekday() < 5)
    ]


def card_file(cards_dir, lang: str, name: str) -> Path | None:
    """Картинка карточки по имени: номер в названии файла заранее не известен."""
    pattern = re.compile(rf"{lang}-\d+-{name}\.png")
    return next((p for p in sorted(Path(cards_dir).glob("*.png")) if pattern.fullmatch(p.name)), None)


def reel_file(cards_dir, lang: str, day: str) -> Path | None:
    """Сегодняшний ролик для поста «термин дня» (его кладёт команда reel); ролик есть только на русском."""
    path = Path(cards_dir) / f"reel-{day}.mp4"
    return path if lang == "ru" and path.exists() else None


def main_caption(data: dict, lang: str) -> str:
    """Заголовок дня, подводка, до трёх событий и оговорка. Пусто — обзора дня нет."""
    i = LANGS.index(lang)
    brief = data["brief"].get(lang) or {}
    if not brief:
        return ""
    headline, lead = _headline(data, lang)
    points = [
        f"— {f'<b>{escape(topic)}</b>: ' if topic else ''}{escape(_clip(_first(text), 160))}"
        for topic, text in map(_topic, (brief.get("points") or [])[:3])
    ]
    while True:
        blocks = [f"<b>{escape(headline)}</b>", escape(lead), "\n".join(points), f"<i>{escape(UI['disclaimer'][i])}</i>"]
        text = "\n\n".join(block for block in blocks if block)
        if len(text) <= CAPTION or not points:
            return text
        points.pop()  # не помещается — убираем события с конца


def term_caption(data: dict, lang: str) -> str:
    """Термин дня из обзора и его объяснение. Пусто — термина нет."""
    i = LANGS.index(lang)
    brief = data["brief"].get(lang) or {}
    term = str(brief.get("term") or "").strip()
    if not term:
        return ""
    explained = _clip(brief.get("term_explained", ""), 800)
    return "\n\n".join(filter(None, (f"<b>{escape(UI['term'][i])}: {escape(term)}</b>", escape(explained))))


def markets_caption(data: dict, lang: str) -> str:
    """Те же строки, что на карточке «Рынки за день». Пусто — котировок нет."""
    i = LANGS.index(lang)
    lines = []
    for _, symbols in POST_ROWS:
        for symbol in symbols:
            quote = data["quotes"].get(symbol)
            if quote:
                name = NAMES[symbol][i] if symbol in NAMES else quote["name"]
                lines.append(f"{escape(name)}: {_pct(quote['change'])[1]}")
    if not lines:
        return ""
    return f"<b>{TEXT['markets'][i]}</b>\n\n" + "\n".join(lines) + f"\n\n<i>{escape(UI['disclaimer'][i])}</i>"


def build(data: dict, lang: str, kind: str, cards_dir) -> tuple[Path, str, tuple[str, str]] | None:
    """Пост целиком: (картинка, подпись, кнопка). None — нет данных или картинки."""
    caption = {"main": main_caption, "term": term_caption, "markets": markets_caption}[kind](data, lang)
    photo = card_file(cards_dir, lang, CARD[kind])
    if not caption or not photo:
        return None
    return photo, caption, (BUTTON[LANGS.index(lang)], f"https://{data['host']}/")
