"""Термины, возвращённые в словарик вручную.

Раньше обзор дня при каждой пересборке получал новый «термин дня», и прежний пропадал: в базе
на день хранится один термин. Теперь термин за день не меняется, а то, что успело пропасть и
нашлось в старой копии базы, записано здесь. Словарик показывает эти термины вместе с остальными.
"""

from datetime import date

# (день, {язык: (термин, объяснение)})
EXTRA: list[tuple[date, dict[str, tuple[str, str]]]] = [
    (date(2026, 11, 30), {
        "ru": (
            "Медвежий рынок",
            "Так называют падение индекса или рынка на 20% и более от недавнего максимума. Nasdaq-100 "
            "в ноябре подошёл к этой черте вплотную, но отскочил. Сама отметка в 20% условна: "
            "исторически она значит меньше, чем кажется, а за падением нередко следует восстановление.",
        ),
        "uk": (
            "Ведмежий ринок",
            "Так називають падіння індексу чи ринку на 20% і більше від нещодавнього максимуму. "
            "Nasdaq-100 у листопаді впритул підійшов до цієї межі, але відскочив. Сама позначка в 20% "
            "умовна: історично вона означає менше, ніж здається, а за падінням нерідко йде відновлення.",
        ),
        "en": (
            "Bear market",
            "A bear market is a drop of 20% or more in an index or market from a recent high. The "
            "Nasdaq-100 came very close to that line in November before bouncing back. The 20% mark is "
            "somewhat arbitrary: historically it means less than it seems, and declines are often "
            "followed by recoveries.",
        ),
    }),
]


def extra_days() -> list[tuple[date, dict]]:
    """Те же термины в виде обзоров дня: (день, {язык: {term, term_explained}})."""
    return [
        (day, {lang: {"term": name, "term_explained": text} for lang, (name, text) in texts.items()})
        for day, texts in EXTRA
    ]
