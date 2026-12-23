"""Ролик «термин дня»: без сети, без Node и без ffmpeg — модель и скрипты подменяются."""

import json
from datetime import datetime
from types import SimpleNamespace

import httpx
import pytest

from finnews import cards, cli, db, reel, telegram
from finnews.config import Config


def script(**changes) -> reel.Script:
    data = {
        "hook": {"phrase": "Почему популярное лекарство вдруг теряет выручку?", "big": "", "note": "",
                 "lines": [{"shape": "cliff", "red": True, "label": "выручка", "cue": ""}]},
        "scenes": [{
            "type": "steps",
            "phrases": ["Пока действует патент, копировать препарат нельзя.", "Через 20{двадцать} лет срок заканчивается.",
                        "Другие компании выпускают дешёвые копии.", "И выручка от лекарства может резко упасть."],
            "steps": [{"text": "Патент защищает", "cue": "патент"}, {"text": "Срок закончился", "cue": "срок"},
                      {"text": "Выручка падает", "cue": "выручка"}],
        }],
        "answer": "Это называют патентным обрывом.", "answer_cue": "патентным",
        "title": ["Патентный", "обрыв"], "alt": "или patent cliff",
    }
    return reel.Script.model_validate(data | changes)


def test_convert():
    data = reel.convert(script(answer="Это называют патентным обрывом"))
    assert data["lines"][-1] == "Это называют патентным обрывом."  # точку модель иногда забывает
    assert [s["type"] for s in data["scenes"]] == ["hook", "steps"]
    assert sum(s["lines"] for s in data["scenes"]) == len(data["lines"]) - 1
    assert data["lines"][2] == "Через 20{двадцать} лет срок заканчивается."

    def number(result):
        part = {"label": "цена\nакции", "value": "$100", "cue": "сто"}
        return [{"type": "number", "phrases": ["Возьмём одну акцию за сто долларов.", "Прибыль на неё за год — пять долларов.",
                                               "Делим одно на другое.", "Получаем двадцать.",
                                               "Столько годовых прибылей вы платите сразу."],
                 "top": part, "bottom": part | {"value": "$5"}, "divide_cue": "Делим",
                 "result": part | {"value": result}, "cells_cue": "Столько"}]

    cells = reel.convert(script(scenes=number("20")))["scenes"][1]["cells"]
    assert cells == {"count": 20, "cue": "Столько"}

    def stairs(cue):
        return [*script().model_dump()["scenes"], {
            "type": "lines", "phrases": ["Один шаг вниз не страшен,", "а следующие уже заметнее."], "title": "Шаг за шагом",
            "lines": [{"shape": "stairs", "red": True, "label": "оценка", "cue": cue}], "cross_cue": ""}]

    assert reel.convert(script(scenes=stairs("Один")))["scenes"][2]["series"][0]["until"] == "end"

    bad = {
        "график стоит пустым": {"scenes": stairs("следующие")},
        "равным": {"scenes": number("19")},
        "Это называют": {"answer": "Вот что такое патентный обрыв."},
        "произношения": {"answer": "Это называют patent cliff."},
        "знаков < >": {"alt": "</script>"},
        "title": {"title": ["Слишком длинная строка термина"]},
        "год в": {"answer": "Это называют обрывом 1990-х{девяностых}."},
        "вместе показывать нельзя": {"hook": {"phrase": "Почему популярное лекарство вдруг теряет выручку?", "big": "", "note": "", "lines": [
            {"shape": "cliff", "red": True, "label": "а", "cue": ""}, {"shape": "rise", "red": False, "label": "б", "cue": ""}]}},
    }
    for message, changes in bad.items():
        with pytest.raises(reel.Rejected, match=message):
            reel.convert(script(**changes))


def test_reel(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("ELEVENLABS_API_KEY", "test")
    cfg = Config(db_path=str(tmp_path / "t.db"))
    conn = db.connect(cfg.db_path)
    assert not reel.pending(conn)  # обзора ещё нет
    day = datetime.now().astimezone().date().isoformat()
    text = {"overview": "Обзор", "points": [], "term": "Патентный <обрыв>", "term_explained": "Объяснение. " * 60}
    db.save_brief(conn, day, json.dumps({lang: text for lang in ("ru", "uk", "en")}, ensure_ascii=False))
    assert reel.pending(conn)

    asked, ran = [], []

    def parse(**kw):
        asked.append(kw["messages"][0]["content"])
        # первый вариант не проходит проверку — замечание должно уйти модели
        output = script(answer="Вот так.") if len(asked) == 1 else script()
        return SimpleNamespace(stop_reason="end_turn", parsed_output=output)

    broken = True

    def run(name, *args, timeout=60):
        ran.append(name)
        for folder in ("audio", "renders"):
            (reel.REELS / folder).mkdir(parents=True, exist_ok=True)
        if name == "voice.mjs":
            for suffix in ("mp3", "json"):
                (reel.REELS / "audio" / f"{day}-artem.{suffix}").write_text("{}")
        if name == "make.mjs":
            if broken:
                raise RuntimeError("видео не собралось")
            (reel.REELS / "renders" / f"{day}.mp4").write_bytes(b"mp4")
        return ""

    client = SimpleNamespace(messages=SimpleNamespace(parse=parse))
    with pytest.raises(RuntimeError, match="не собралось"):
        reel.make(cfg, conn, client=client, run=run)
    # отказ с замечанием, исправленный вариант, вычитка
    assert len(asked) == 3 and "Это называют" in asked[1] and reel.REVIEW in asked[2]
    assert ran == ["build.mjs", "build.mjs", "voice.mjs", "make.mjs"]

    # следующая сборка идёт с чистой папки: сценарий и голос берутся из keep, второй раз не оплачиваются
    def clean():
        for folder in ("terms", "audio", "renders"):
            for file in (reel.REELS / folder).glob("*"):
                file.unlink()

    clean()
    ran.clear()
    broken = False
    assert reel.make(cfg, conn, client=client, run=run) == day
    assert ran == ["make.mjs"] and len(asked) == 3
    clean()
    ran.clear()
    assert reel.make(cfg, conn, client=client, run=run) == day and not ran

    # ролик лежит рядом с карточками; повторная публикация не удваивает блок
    cards.build(cfg, conn, out_dir="site", shot=lambda *a: False)
    assert reel.publish("example.com") == day and reel.publish("example.com") == day
    listing = (tmp_path / "site" / "cards" / "index.html").read_text(encoding="utf-8")
    assert listing.count("<video") == 1 and f'href="reel-{day}.mp4" download' in listing
    assert "Патентный &lt;обрыв&gt;" in listing and "Патентный <обрыв>" not in listing
    assert (tmp_path / "site" / "cards" / f"reel-{day}.mp4").read_bytes() == b"mp4"
    post = reel.tweet(reel.about(day), "example.com")
    assert len(post) - len("example.com") + reel.LINK <= reel.TWEET and post.endswith("example.com")

    seen = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200 if len(seen) == 1 else 400, json={"ok": False, "description": "chat not found"})

    video = tmp_path / "site" / "cards" / f"reel-{day}.mp4"
    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        telegram.send_video("TOKEN", "1", video, post, html=True, button=("Читать", "https://example.com/"), client=http)
        assert seen[0].url.path.endswith("/botTOKEN/sendVideo")
        body = seen[0].content.decode("utf-8", "replace")
        assert "inline_keyboard" in body and "HTML" in body
        with pytest.raises(RuntimeError, match="chat not found") as error:
            telegram.send_video("TOKEN", "1", video, post, client=http)
        assert "TOKEN" not in str(error.value)

    # пост «термин дня» в канал уходит роликом, а без сегодняшнего ролика — картинкой
    cfg = Config(db_path=cfg.db_path, telegram_token="TOKEN", telegram_chat_id="@chan")
    args = SimpleNamespace(to="", dry_run=False, kind="term", lang="ru", hours=24, out="site")
    (video.parent / "ru-01-term.png").write_bytes(b"png")
    sent = []
    monkeypatch.setattr(telegram, "send_video", lambda token, chat, file, *a, **kw: sent.append((chat, file.name, kw["html"])))
    monkeypatch.setattr(telegram, "send_photo", lambda token, chat, file, *a, **kw: sent.append((chat, file.name)))
    cli.cmd_post(cfg, conn, args)
    assert db.get(conn, "post:term")[0]
    video.unlink()
    cli.cmd_post(cfg, conn, args)
    assert sent == [("@chan", f"reel-{day}.mp4", True), ("@chan", "ru-01-term.png")]
