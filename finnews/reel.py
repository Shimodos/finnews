"""Ролик «термин дня»: сценарий от Claude, голос ElevenLabs, видео 1080×1920 и место на странице карточек.

Рисует и сводит ролик папка reels (Node, HyperFrames, ffmpeg); здесь — сценарий, порядок шагов
и хранение. Ролик один на день: сайт собирается несколько раз в сутки, поэтому готовое видео,
сценарий и озвучка лежат в reels/keep (на GitHub — в ветке data вместе с базой), и следующая
сборка ничего не оплачивает заново.
"""

import json
import os
import re
import shutil
import subprocess
from datetime import datetime
from html import escape
from pathlib import Path
from typing import Literal

import anthropic
from pydantic import BaseModel

from . import db
from .cards import REEL_END, REEL_START, TEXT, _clip, find_browser
from .config import Config
from .site import _loads

REELS = Path("reels")
VOICE = "artem"
TRIES = 5  # сколько раз обращаться к модели: сценарий, вычитка и исправления по замечаниям проверки
TWEET = 280  # предел поста в X; любая ссылка считается там за 23 знака
LINK = 23

Shape = Literal["rise", "rise-soft", "flat", "slow", "cliff", "stairs", "average-short", "average-long"]
# Сколько знаков подписи помещается у каждой линии: место подписи задано в reels/scenes.mjs
LABEL = {
    "rise": 18, "rise-soft": 18, "flat": 18, "slow": 15, "cliff": 18, "stairs": 18,
    "average-short": 18, "average-long": 11,
}
AVERAGES = {"average-short", "average-long"}
# Какие линии можно показать вместе: у остальных пар подписи налезают друг на друга
PAIRS = [{up, low} for up in ("rise", "rise-soft") for low in ("flat", "slow")] + [AVERAGES]


class Mark(BaseModel):
    text: str
    cue: str


class Line(BaseModel):
    shape: Shape
    red: bool
    label: str
    cue: str


class Circle(BaseModel):
    type: Literal["circle"]
    phrases: list[str]
    nodes: list[Mark]
    center: Mark


class Steps(BaseModel):
    type: Literal["steps"]
    phrases: list[str]
    steps: list[Mark]


class Lines(BaseModel):
    type: Literal["lines"]
    phrases: list[str]
    title: str
    lines: list[Line]
    cross_cue: str


class Part(BaseModel):
    label: str
    value: str
    cue: str


class Number(BaseModel):
    type: Literal["number"]
    phrases: list[str]
    top: Part
    bottom: Part
    divide_cue: str
    result: Part
    cells_cue: str


class Hook(BaseModel):
    phrase: str
    lines: list[Line]
    big: str
    note: str


class Script(BaseModel):
    hook: Hook
    scenes: list[Circle | Steps | Lines | Number]
    answer: str
    answer_cue: str
    title: list[str]
    alt: str


SYSTEM = """Ты пишешь сценарий короткого вертикального ролика «термин дня» для начинающего \
инвестора. Диктор читает текст вслух, на экране — простые схемы. Тебе дают термин и его объяснение.

Как устроен ролик:
1. hook.phrase — вопрос, который цепляет и на который термин отвечает. Сам термин в нём не называй.
2. Одна или две сцены по 2-5 коротких фраз: объясняют суть по шагам, причина — следствие.
3. answer — последняя фраза: «Это называют» и термин в творительном падеже: «Это называют патентным \
обрывом», «Это называют кредитными спредами».
Всего 5-8 фраз и 240-400 знаков. Каждая фраза — до 70 знаков, обычные слова, разговорный русский \
без канцелярита. Каждая фраза — отдельное предложение; длинное предложение можно разбить на две \
фразы. Запятые — только по правилам русского языка, перед числом-сказуемым ставь тире: «Прибыль — 5».

Что говорить:
- только то, что есть в объяснении, и общеизвестную суть термина. Не добавляй компаний, дат, \
событий и цифр, которых нет в объяснении; исключение — круглые условные числа в сцене number;
- ролик смотрят и через год: не ссылайся на сегодняшние новости;
- объясняй, но не советуй покупать или продавать и не обещай, что будет с ценой: «может», «часто».

Произношение: у каждого слова с цифрами, латиницей или сокращением укажи в фигурных скобках, как \
его читать, в нужном падеже: 50{пятьдесят}, P/E{пи-и}, ETF{и-ти-эф}, 20%{двадцать-процентов}. \
Чтение должно точно совпадать с написанным. Годы цифрами не пиши: «после девяностых», а не «после \
1990-х». Скобки ставь только во фразах (phrase, phrases, answer), без пробелов перед ними. Внутри скобок \
вместо пробела пиши дефис.

cue — метка времени: начало слова из фраз ЭТОЙ ЖЕ сцены, на котором картинка меняется. Берётся \
первое слово сцены с таким началом, поэтому выбирай слово, которое раньше в сцене не звучит. \
Для слова со скобками указывай то, что до скобок. Метки одной сцены идут в порядке речи, все разные.

Виды сцен (выбирай ту, что честно показывает смысл термина):
- steps — 3-4 события по порядку. steps[].text — до 20 знаков.
- circle — замкнутый круг, где четвёртое звено возвращает к первому. Ровно 4 nodes: text — две \
строки через \\n, в строке до 11 знаков; center — до 14 знаков, её cue звучит в последней фразе, но \
не последним словом. Только если круг настоящий.
- lines — график-схема: title до 32 знаков и одна или две линии. Линии: rise и rise-soft (рост), \
flat (стоит на месте), slow (растёт еле-еле), cliff (держится и резко падает), stairs (спускается ступенями, каждая \
больше прошлой). Движение линии не должно спорить со словами диктора: если он говорит «падение \
невелико», обрыв не подходит. Вместе можно rise или rise-soft с flat или slow; cliff и stairs — \
только по одной. Пара average-short (сверху, потом падает) и average-long \
(почти ровная) пересекается: рисуй её, только если смысл в пересечении, тогда cross_cue — слово, \
на котором линии сошлись, а cue линий звучат раньше; иначе cross_cue пустая строка. cue первой \
линии — слово из первой фразы сцены: одна линия рисуется с него до конца сцены. red — главная линия, такая одна. label — до 15 знаков (у average-long до 11).
- number — одно число делят на другое: result.value — целое от 2 до 20 и точно равно частному. \
value у top и bottom — до 5 знаков, label — две короткие строки через \\n, до 9 знаков в строке. \
Порядок меток: top, bottom, divide_cue, result, cells_cue. cells_cue — первое слово фразы после \
результата, где объясняешь, что он значит.

hook: либо 1-2 линии (правила те же, пару average-* бери вместе; cue не нужен — пустая строка), \
а big и note пустые; либо lines пустой, big — число или обозначение по теме до 5 знаков, note — до \
28 знаков. Лучше линии, если термин про рост, падение или разрыв. Знак вопроса и слова в big не годятся.

title — термин для последнего экрана: одна или две строки, до 16 знаков в строке, без скобок. \
alt — другое название или английский вариант, до 34 знаков, например «или patent cliff». \
answer_cue — начало слова из answer, с которого звучит сам термин."""


REVIEW = """Перед озвучкой вычитай этот сценарий как строгий редактор и верни его целиком, \
исправив только ошибки:
- грамматика: падежи (особенно термин после «Это называют»), согласование, запятые, естественность \
каждой фразы вслух;
- чтение в скобках: точно ли оно совпадает с написанным и стоит ли в нужном падеже;
- смысл: нет ли утверждений, которых нет в объяснении, и не искажена ли причина со следствием;
- картинка: не спорят ли линии и подписи с тем, что говорит диктор; метки cue на месте.
Если ошибок нет, верни сценарий без изменений."""


class Rejected(Exception):
    """Сценарий не прошёл проверку; текст — замечание для модели."""


def _words(phrases) -> list[str]:
    return " ".join(phrases).split()


def _need(ok, message: str) -> None:
    if not ok:
        raise Rejected(message)


def _series(lines: list[Line], cross: str = "") -> list[dict]:
    """Линии графика в том виде, в каком их ждёт reels/scenes.mjs."""
    shapes = [line.shape for line in lines]
    _need(1 <= len(lines) <= 2, "на графике должна быть одна или две линии")
    if len(lines) == 2:
        _need(set(shapes) in PAIRS, f"линии {' и '.join(shapes)} вместе показывать нельзя")
    else:
        _need(shapes[0] not in AVERAGES, "average-short и average-long показываются только вместе")
    _need(sum(line.red for line in lines) == 1, "красной должна быть ровно одна линия графика")
    result = []
    for line in lines:
        _need(len(line.label) <= LABEL[line.shape], f"подпись «{line.label}» длиннее {LABEL[line.shape]} знаков")
        item = {"shape": line.shape, "color": "red" if line.red else "grey", "label": line.label}
        if cross:  # до пересечения линии стоят на полпути, на нужном слове сходятся
            item |= {"draws": [[line.cue, 0.52, 1.6], [cross, 1, 1.6]], "labelCue": line.cue}
        elif line.cue:  # одна линия рисуется всю сцену, вслед за речью; две — каждая на своём слове
            item |= {"cue": line.cue} | ({"until": "end"} if len(lines) == 1 else {"duration": 1.8})
        result.append(item)
    return result


def _scene(s) -> dict:
    _need(2 <= len(s.phrases) <= 5, "в сцене должно быть от двух до пяти фраз")
    base = {"type": s.type, "lines": len(s.phrases)}
    if isinstance(s, Steps):
        _need(3 <= len(s.steps) <= 4, "шагов должно быть три или четыре")
        for step in s.steps:
            _need(len(step.text) <= 20, f"шаг «{step.text}» длиннее 20 знаков")
        return base | {"steps": [step.model_dump() for step in s.steps]}
    if isinstance(s, Circle):
        _need(len(s.nodes) == 4, "в круге должно быть ровно четыре звена")
        for node in s.nodes:
            rows = node.text.split("\n")
            _need(len(rows) <= 2 and max(map(len, rows)) <= 11, f"звено «{node.text}» не помещается: две строки по 11 знаков")
        _need(len(s.center.text) <= 14, f"надпись в круге «{s.center.text}» длиннее 14 знаков")
        return base | {"nodes": [node.model_dump() for node in s.nodes], "center": s.center.model_dump()}
    if isinstance(s, Lines):
        _need(len(s.title) <= 32, f"заголовок «{s.title}» длиннее 32 знаков")
        averages = {line.shape for line in s.lines} == AVERAGES
        _need(averages == bool(s.cross_cue), "cross_cue нужна паре average-short и average-long, и только ей")
        _need(all(line.cue for line in s.lines), "у каждой линии в сцене lines должна быть cue")
        opening = s.phrases[0].lower().split()
        _need(any(word.startswith(line.cue.lower()) for line in s.lines for word in opening),
              "хотя бы одна линия должна начинаться на слове из первой фразы сцены, иначе график стоит пустым")
        scene = base | {"title": s.title, "series": _series(s.lines, s.cross_cue)}
        return scene | ({"mark": s.cross_cue} if s.cross_cue else {})
    numbers = [re.sub(r"[^\d.]", "", part.value.replace(",", ".")) for part in (s.top, s.bottom, s.result)]
    try:
        top, bottom, result = map(float, numbers)
    except ValueError:
        raise Rejected("value в сцене number должно быть числом, например $100") from None
    _need(bottom and top / bottom == result and result in range(2, 21), "result.value должно быть целым от 2 до 20 и равным top ÷ bottom")
    for part in (s.top, s.bottom, s.result):
        _need(len(part.value) <= 5, f"«{part.value}» длиннее 5 знаков")
        rows = part.label.split("\n")
        _need(len(rows) <= 2 and max(map(len, rows)) <= 9, f"подпись «{part.label}» не помещается: две строки по 9 знаков")
    return base | {
        "top": s.top.model_dump(), "bottom": s.bottom.model_dump(), "divide": s.divide_cue,
        "result": {**s.result.model_dump(), "value": str(int(result))},
        "cells": {"count": int(result), "cue": s.cells_cue},
    }


def convert(script: Script) -> dict:
    """Ответ модели -> файл reels/terms/<день>.json. Rejected — что в нём не так."""
    text = json.dumps(script.model_dump(), ensure_ascii=False)
    _need(not re.search(r"[<>`]", text), "в тексте не должно быть знаков < > и `")
    hook = script.hook
    spoken = [hook.phrase, *(p for s in script.scenes for p in s.phrases), script.answer.rstrip(" .") + "."]
    phrases = [" ".join(p.split()) for p in spoken]
    shown = [re.sub(r"\{.*?\}", "", p) for p in phrases]
    _need(1 <= len(script.scenes) <= 2, "сцен после вопроса должно быть одна или две")
    _need(5 <= len(phrases) <= 9, f"фраз {len(phrases)}, а нужно от 5 до 8")
    _need(220 <= sum(map(len, shown)) <= 440, f"в тексте {sum(map(len, shown))} знаков, а нужно 240-400")
    for phrase, plain in zip(phrases, shown):
        _need(plain and len(plain) <= 74, f"фраза «{plain}» длиннее 70 знаков")
        for word in phrase.split():
            _need(re.fullmatch(r"[^{}]*|[^{}]+\{[^{}]+\}[^{}]*", word), f"скобки в слове «{word}» расставлены неверно")
            _need("{" in word or not re.search(r"[0-9A-Za-z%$€]", word), f"у слова «{word}» нет произношения в скобках")
            _need(not re.search(r"(?<!\d)(19|20)\d\d(?!\d)", word.split("{")[0]), f"год в «{word}» нужно написать словами")
            said = re.search(r"\{(.+?)\}", word)
            _need(not said or not re.search(r"[0-9A-Za-z%$€]", said[1]), f"произношение в «{word}» должно быть русскими буквами")
    _need(shown[0].endswith("?"), "первая фраза должна быть вопросом")
    _need(shown[-1].startswith("Это называют "), "последняя фраза должна начинаться словами «Это называют»")
    title = [row.strip() for row in script.title]
    _need(1 <= len(title) <= 2 and all(0 < len(row) <= 16 for row in title), "title — одна или две строки до 16 знаков")
    _need(len(script.alt) <= 34, f"alt «{script.alt}» длиннее 34 знаков")
    first: dict = {"type": "hook", "lines": 1}
    if hook.lines:
        series = _series([line.model_copy(update={"cue": ""}) for line in hook.lines])
        first["series"] = [{**s, "after": 0.6 + 0.3 * n, "duration": 2.0} for n, s in enumerate(series)]
    else:
        _need(0 < len(hook.big) <= 5 and len(hook.note) <= 28, "в hook нужны линии или big до 5 знаков и note до 28")
        first |= {"big": hook.big, "note": hook.note}
    return {
        "lines": phrases,
        "scenes": [first, *map(_scene, script.scenes)],
        "final": {"title": title, "alt": script.alt, "cue": script.answer_cue},
    }


def node(*args: str, timeout: int = 60) -> str:
    """Запускает скрипт из папки reels. Ошибка — RuntimeError с последней строкой вывода."""
    program = os.getenv("FINNEWS_NODE") or shutil.which("node")
    if not program:
        raise RuntimeError("не найден Node")
    env = dict(os.environ)
    if browser := find_browser():
        env["HYPERFRAMES_BROWSER_PATH"] = browser
    # Скриптам ролика ключ Claude и токен бота ни к чему
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "TELEGRAM_BOT_TOKEN"):
        env.pop(name, None)
    if args[0] != "voice.mjs":
        env.pop("ELEVENLABS_API_KEY", None)
    done = subprocess.run(
        [program, *args], cwd=REELS, env=env, capture_output=True, text=True, encoding="utf-8",
        errors="replace", timeout=timeout,
    )
    if done.returncode:
        lines = (done.stderr.strip() or done.stdout.strip() or "без сообщения").splitlines()
        raise RuntimeError(" / ".join(lines[-3:])[:500])
    return done.stdout


def write_script(cfg: Config, day: str, term: str, explained: str, client=None, run=node) -> dict:
    """Просит у Claude сценарий, проверяет его пробной сборкой страницы и отдаёт на вычитку.

    Всё это — до траты на озвучку. Правки редактора проходят ту же проверку.
    """
    client = client or anthropic.Anthropic()
    path = REELS / "terms" / f"{day}.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    task = f"Термин: {term}\nОбъяснение: {explained}"
    messages: list[dict] = [{"role": "user", "content": task}]
    problem, reviewing = "", False
    for _ in range(TRIES):
        response = client.messages.parse(
            model=cfg.digest_model,
            max_tokens=16000,
            output_config={"effort": "medium"},
            system=SYSTEM,
            messages=messages,
            output_format=Script,
        )
        if response.stop_reason != "end_turn" or response.parsed_output is None:
            raise RuntimeError(f"сценарий не написан: stop_reason={response.stop_reason}")
        script = response.parsed_output
        try:
            data = convert(script)
            path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
            run("build.mjs", day)
            if reviewing:
                return data
            reviewing, note = True, REVIEW
        except (Rejected, RuntimeError) as error:
            problem = str(error)
            note = f"Проверка его не приняла: {problem}. Исправь это, остальное по возможности сохрани."
        # Невычитанный сценарий на диске не оставляем: следующая сборка приняла бы его за готовый
        path.unlink(missing_ok=True)
        # Ответ прикладываем текстом внутри нового запроса, а не репликой модели
        messages = [{"role": "user", "content": f"{task}\n\nСценарий:\n{script.model_dump_json()}\n\n{note}"}]
    raise RuntimeError(f"сценарий не прошёл проверку: {problem or 'не хватило попыток'}")


def today(conn) -> tuple[str, str, str] | None:
    """(день, термин, объяснение) из сегодняшнего обзора; None — обзора или термина ещё нет."""
    day = datetime.now().astimezone().date().isoformat()
    for row in db.all_briefs(conn):
        if row["day"] == day:
            text = _loads(row["data"]).get("ru") or {}
            term = str(text.get("term") or "").strip()
            return (day, term, str(text.get("term_explained") or "").strip()) if term else None
    return None


def _files(day: str) -> dict[str, Path]:
    return {
        "script": Path("terms") / f"{day}.json",
        "voice": Path("audio") / f"{day}-{VOICE}.mp3",
        "words": Path("audio") / f"{day}-{VOICE}.json",
        "about": Path("renders") / f"{day}.json",  # термин и объяснение — для подписи под роликом
        "video": Path("renders") / f"{day}.mp4",
    }


def _copy(source: Path, target: Path, days) -> None:
    for day in days:
        for file in _files(day).values():
            if (source / file).exists():
                (target / file).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source / file, target / file)


def _kept_days(folder: Path) -> list[str]:
    """Дни, за которые в папке есть готовое видео, от нового к старому."""
    return sorted((p.stem for p in (folder / "renders").glob("20??-??-??.mp4")), reverse=True)


def restore() -> None:
    """Возвращает на место то, что сохранила прошлая сборка."""
    keep = REELS / "keep"
    _copy(keep, REELS, {p.name[:10] for p in keep.glob("*/20??-??-??*")})


def pending(conn) -> bool:
    """Нужно ли сегодня собирать ролик: ключ и термин есть, а видео ещё нет."""
    restore()
    found = today(conn)
    return bool(os.getenv("ELEVENLABS_API_KEY", "").strip() and found and not (REELS / _files(found[0])["video"]).exists())


def make(cfg: Config, conn, *, client=None, run=node) -> str | None:
    """Собирает сегодняшний ролик, если его ещё нет. Возвращает день готового ролика или None."""
    if not pending(conn):
        found = today(conn)
        return found[0] if found and (REELS / _files(found[0])["video"]).exists() else None
    day, term, explained = today(conn)
    files = {name: REELS / file for name, file in _files(day).items()}
    try:
        if not files["script"].exists():
            files["voice"].unlink(missing_ok=True)
            files["words"].unlink(missing_ok=True)
            write_script(cfg, day, term, explained, client=client, run=run)
        if not (files["voice"].exists() and files["words"].exists()):
            run("voice.mjs", day, timeout=180)
        run("make.mjs", day, timeout=900)
        if not files["video"].exists():
            raise RuntimeError("видео не появилось")
        files["about"].write_text(json.dumps({"term": term, "explained": explained}, ensure_ascii=False), encoding="utf-8")
    finally:
        # Даже при сбое: сценарий и озвучка уже оплачены, следующая сборка продолжит с них.
        # Прошлое видео остаётся, пока не готово новое.
        ready = _kept_days(REELS)[:1]
        shutil.rmtree(REELS / "keep", ignore_errors=True)
        _copy(REELS, REELS / "keep", {day, *ready})
    return day


def tweet(about: dict, host: str) -> str:
    """Текст к ролику для X: термин, объяснение и адрес сайта, вместе не длиннее 280 знаков."""
    head = f"{about['term']}\n\n"
    room = TWEET - LINK - len(head) - 2
    return f"{head}{_clip(about['explained'], room)}\n\n{host}"


def about(day: str) -> dict:
    return json.loads((REELS / _files(day)["about"]).read_text(encoding="utf-8"))


def publish(host: str, out_dir: str = "site") -> str | None:
    """Кладёт последний готовый ролик в site/cards и показывает его на странице карточек."""
    folder = Path(out_dir) / "cards"
    listing = folder / "index.html"
    days = [day for day in _kept_days(REELS) if (REELS / _files(day)["about"]).exists()]
    if not days or not listing.exists():
        return None
    day = days[0]
    for old in folder.glob("reel-*.mp4"):
        old.unlink()
    name = f"reel-{day}.mp4"
    shutil.copy2(REELS / _files(day)["video"], folder / name)
    info = about(day)
    block = (
        f'<h3>{TEXT["reel"][0]}</h3><p class="hint">{TEXT["reel_hint"][0]}</p>'
        f'<figure><video src="{name}" controls playsinline preload="metadata" width="270" height="480"></video>'
        f'<figcaption>{day} · {escape(info["term"])}</figcaption></figure>'
        f'<p><a class="get" href="{name}" download>{TEXT["reel_get"][0]}</a></p>'
        f'<h4>{TEXT["reel_caption"][0]}</h4><textarea readonly rows="8">{escape(tweet(info, host))}</textarea>'
        '<button type="button" onclick="const t=this.previousElementSibling;t.select();'
        f'if(navigator.clipboard)navigator.clipboard.writeText(t.value)">{TEXT["copy"][0]}</button>'
    )
    page = listing.read_text(encoding="utf-8")
    start, end = page.find(REEL_START), page.find(REEL_END)
    if start < 0 or end < 0:
        return None
    listing.write_text(page[: start + len(REEL_START)] + block + page[end:], encoding="utf-8")
    return day
