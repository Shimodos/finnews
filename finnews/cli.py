import argparse
import json
import logging
import os
import subprocess
import sys

from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse

import anthropic
import httpx

from . import cards, db, earnings, edgar, fuel, hours, macro, market, posts, reel, site, telegram
from .collect import collect
from .config import load_config, yahoo_ticker_feed
from .llm import build_brief, build_digest, build_weekly, explain_movers, group_events, score_articles


def cmd_collect(cfg, conn, args) -> None:
    stats = collect(cfg, conn)
    for source, n in stats.items():
        print(f"{source}: {'недоступна' if n < 0 else f'+{n}'}")
    print(f"Всего новых: {sum(n for n in stats.values() if n > 0)}")


def cmd_score(cfg, conn, args) -> None:
    print(f"Оценено статей: {score_articles(cfg, conn)}")


def cmd_digest(cfg, conn, args) -> None:
    text, ids = build_digest(cfg, conn, hours=args.hours)
    if not text:
        print("Нет новостей для дайджеста.")
        return
    if args.dry_run or not (cfg.telegram_token and cfg.telegram_chat_id):
        if not args.dry_run:
            print("TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID не заданы — вывожу в консоль.\n", file=sys.stderr)
        print(text)
        return
    telegram.send(cfg.telegram_token, cfg.telegram_chat_id, text)
    db.mark_digested(conn, ids)
    conn.commit()
    print(f"Дайджест отправлен ({len(ids)} новостей).")


def cmd_run(cfg, conn, args) -> None:
    cmd_collect(cfg, conn, args)
    cmd_score(cfg, conn, args)
    cmd_digest(cfg, conn, args)


def cmd_site(cfg, conn, args) -> None:
    path = site.build(cfg, conn, hours=args.hours, out_dir=args.out)
    print(f"Страница собрана: {path.resolve()}")


def cmd_cards(cfg, conn, args) -> None:
    """Карточки для Instagram: страницы и картинки в папке cards внутри сайта."""
    total, images = cards.build(cfg, conn, hours=args.hours, out_dir=args.out)
    note = "" if images == total else " (браузер не найден или не справился — остальные только в HTML)"
    print(f"Карточек для соцсетей: {total}, картинок: {images}{note}")


def cmd_post(cfg, conn, args) -> None:
    """Пост в Telegram из готовых карточек: в канал или, для проверки, в чат из --to."""
    chat = args.to or cfg.telegram_chat_id
    live = bool(cfg.telegram_token and chat) and not args.dry_run
    now = datetime.now(timezone.utc)
    kinds = [args.kind]
    if args.kind == "due":
        # Что пора отправить по расписанию; отметки об отправленном лежат в базе.
        kinds = posts.due(now, {kind: db.get(conn, f"post:{kind}")[0] for kind in posts.KINDS})
        if not kinds:
            print("Постов по расписанию сейчас нет.")
            return
    if not live and not args.dry_run:
        print("TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID не заданы — вывожу в консоль.\n", file=sys.stderr)
    data = cards.collect(cfg, conn, hours=args.hours)
    failed = False
    for kind in kinds:
        post = posts.build(data, args.lang, kind, Path(args.out) / "cards")
        if not post:
            print(f"Пост «{kind}» не собран: нет данных за сутки или картинки (сначала команда cards).")
            continue
        photo, caption, button = post
        # Термин дня выходит роликом; нет сегодняшнего ролика — картинкой.
        today = data["now"].date().isoformat()
        video = posts.reel_file(Path(args.out) / "cards", args.lang, today) if kind == "term" else None
        if not live:
            print(f"{'Ролик' if video else 'Картинка'}: {video or photo}\nКнопка: {button[0]} -> {button[1]}\n\n{caption}\n")
            continue
        try:
            if video:
                telegram.send_video(cfg.telegram_token, chat, video, caption, html=True, button=button)
            else:
                telegram.send_photo(cfg.telegram_token, chat, photo, caption, button=button)
        except (RuntimeError, OSError, httpx.HTTPError) as error:
            # У ошибок httpx в тексте адрес запроса с токеном — печатаем только её вид.
            reason = error if isinstance(error, RuntimeError) else type(error).__name__
            print(f"Пост «{kind}» не отправлен: {reason}", file=sys.stderr)
            failed = True
            continue
        print(f"Пост «{kind}» отправлен: {chat}")
        if not args.to:
            # Отметка только для канала: пробная отправка себе повторной публикации не мешает.
            db.put(conn, f"post:{kind}", now.date().isoformat())
            conn.commit()
    if failed:
        sys.exit(1)


def cmd_reel(cfg, conn, args) -> None:
    """Ролик «термин дня»: собрать раз в день, положить на страницу карточек, прислать владельцу."""
    if args.pending:
        sys.exit(0 if reel.pending(conn) else 1)
    failed = False
    try:
        day = reel.make(cfg, conn)
        print(f"Ролик готов: {day}" if day else "Ролик сегодня не нужен: нет термина или ключа ELEVENLABS_API_KEY.")
    except (RuntimeError, OSError, subprocess.SubprocessError, anthropic.APIError) as error:
        print(f"Ролик не собран: {error}", file=sys.stderr)
        day, failed = None, True
    host = urlparse(cfg.site_url).netloc or "finnews.app"
    shown = reel.publish(host, args.out)
    print(f"На странице карточек ролик за {shown}." if shown else "На странице карточек ролика нет.")
    chat = args.to or cfg.telegram_owner_id
    if day and day == shown and cfg.telegram_token and chat and (args.to or db.get(conn, "post:reel")[0] != day):
        try:
            video = Path(args.out) / "cards" / f"reel-{day}.mp4"
            telegram.send_video(cfg.telegram_token, chat, video, reel.tweet(reel.about(day), host))
            print("Ролик отправлен в личный чат.")
            if not args.to:
                db.put(conn, "post:reel", day)
                conn.commit()
        except (RuntimeError, OSError, httpx.HTTPError) as error:
            # У ошибок httpx в тексте адрес запроса с токеном — печатаем только её вид.
            reason = error if isinstance(error, RuntimeError) else type(error).__name__
            print(f"Ролик не отправлен: {reason}", file=sys.stderr)
            failed = True
    if failed:
        sys.exit(1)


def cmd_events(cfg, conn, args) -> None:
    print(f"Событий с повторами склеено: {group_events(cfg, conn, hours=args.hours)}")


def cmd_movers(cfg, conn, args) -> None:
    print(f"Лидеров дня с объяснением: {explain_movers(cfg, conn, hours=args.hours)}")


def cmd_brief(cfg, conn, args) -> None:
    done = build_brief(cfg, conn, hours=args.hours)
    print("Обзор дня готов." if done else "Нет новостей для обзора дня.")


def cmd_prices(cfg, conn, args) -> dict:
    data = market.snapshot(cfg)
    if not data["quotes"]:
        print("Котировки недоступны — страница соберётся без них.")
        return data
    data["earnings"] = earnings.upcoming(cfg)
    data["hours"] = hours.upcoming()
    db.save_market(conn, json.dumps(data, ensure_ascii=False))
    conn.commit()
    print(f"Котировок получено: {len(data['quotes'])}")
    print(f"Отчётов в календаре: {sum(len(d['items']) for d in data['earnings'])}")
    return data


def cmd_fuel(cfg, conn, args) -> None:
    """Цены на бензин: данные недельные, поэтому чаще раза в 12 часов не запрашиваем."""
    saved, when = db.get(conn, "fuel")
    age = (datetime.now(timezone.utc) - datetime.fromisoformat(when)).total_seconds() / 3600 if when else None
    if age is not None and age < MACRO_MAX_AGE_HOURS and not getattr(args, "force", False):
        print(f"Цены на бензин свежие (обновлены {age:.0f} ч назад) — пропускаю.")
        return
    if not cfg.eia_api_key:
        print("EIA_API_KEY не задан — цена бензина в США, скорее всего, не обновится.")
    sources = {"us": lambda: fuel.us(cfg.eia_api_key), "eu": fuel.eu}
    data = fuel.refresh(json.loads(saved) if saved else {}, sources)
    db.put(conn, "fuel", json.dumps(data, ensure_ascii=False))
    conn.commit()
    print(f"Цен на бензин: {len(data)}")


def cmd_filings(cfg, conn, args) -> None:
    """Свежие отчёты компаний из SEC EDGAR."""
    if not cfg.sec_contact:
        print("SEC_CONTACT не задан — отчёты компаний из SEC пропускаю.")
        return
    items = edgar.recent(cfg)
    db.put(conn, "filings", json.dumps({"items": items}, ensure_ascii=False))
    conn.commit()
    print(f"Отчётов из SEC: {len(items)}")


def cmd_weekly(cfg, conn, args) -> None:
    """Обзор недели: пишется один раз, в выходные, когда торговая неделя закончилась."""
    today = date.today()
    monday = today - timedelta(days=today.weekday())
    force = getattr(args, "force", False)
    if not force and today.weekday() < 5:
        print("Обзор недели пишется в выходные — пропускаю.")
        return
    if not force and db.get(conn, f"week:{monday.isoformat()}")[0]:
        print("Обзор этой недели уже есть — пропускаю.")
        return
    changes = market.week_changes([*market.INDEXES, *cfg.watchlist], monday)
    done = build_weekly(cfg, conn, monday, changes=changes)
    print("Обзор недели готов." if done else "Нет материала для обзора недели.")


MACRO_MAX_AGE_HOURS = 12  # макроданные меняются редко; чаще не запрашиваем, чтобы беречь лимиты


def cmd_macro(cfg, conn, args) -> None:
    saved, when = db.get(conn, "macro")
    age = (datetime.now(timezone.utc) - datetime.fromisoformat(when)).total_seconds() / 3600 if when else None
    if age is not None and age < MACRO_MAX_AGE_HOURS and not getattr(args, "force", False):
        print(f"Макроданные свежие (обновлены {age:.0f} ч назад) — пропускаю.")
        return
    data = macro.refresh(json.loads(saved) if saved else {})
    db.put(conn, "macro", json.dumps(data, ensure_ascii=False))
    conn.commit()
    print(f"Макропоказателей: {len(data)}")


def cmd_update(cfg, conn, args) -> None:
    """Всё для сайта: сбор, котировки, оценка с переводом, обзор дня, страница."""
    cmd_collect(cfg, conn, args)
    # Новости по лидерам дня — чтобы было чем объяснить их движение.
    leaders = market.movers(cmd_prices(cfg, conn, args))
    if leaders:
        stats = collect(cfg, conn, feeds=[yahoo_ticker_feed(s) for s in leaders])
        print(f"Новости по лидерам дня ({', '.join(leaders)}): +{sum(n for n in stats.values() if n > 0)}")
    cmd_macro(cfg, conn, args)
    cmd_fuel(cfg, conn, args)
    cmd_filings(cfg, conn, args)
    if os.getenv("ANTHROPIC_API_KEY") or os.getenv("ANTHROPIC_AUTH_TOKEN"):
        cmd_score(cfg, conn, args)
        cmd_events(cfg, conn, args)
        cmd_movers(cfg, conn, args)
        cmd_brief(cfg, conn, args)
        cmd_weekly(cfg, conn, args)
    else:
        print("ANTHROPIC_API_KEY не задан — пропускаю оценку, перевод и обзор дня.")
    cmd_site(cfg, conn, args)
    cmd_cards(cfg, conn, args)


def cmd_chat_id(cfg, conn, args) -> None:
    if not cfg.telegram_token:
        sys.exit("Сначала задай TELEGRAM_BOT_TOKEN в .env")
    chats = telegram.find_chat_ids(cfg.telegram_token)
    if not chats:
        print("Сообщений нет. Напиши боту любое сообщение в Telegram и повтори команду.")
    for chat_id, name in chats:
        print(f"{chat_id}  {name}")


def main() -> None:
    parser = argparse.ArgumentParser(prog="finnews", description="Дайджест финансовых новостей")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("collect", help="собрать новости из лент").set_defaults(func=cmd_collect)
    sub.add_parser("score", help="оценить важность новых статей").set_defaults(func=cmd_score)
    sub.add_parser("prices", help="получить котировки для страницы").set_defaults(func=cmd_prices)
    p = sub.add_parser("macro", help="обновить макроданные: ставки, инфляция, безработица")
    p.add_argument("--force", action="store_true", help="обновить, даже если данные свежие")
    p.set_defaults(func=cmd_macro)
    p = sub.add_parser("fuel", help="обновить цены на бензин в США и ЕС")
    p.add_argument("--force", action="store_true", help="обновить, даже если данные свежие")
    p.set_defaults(func=cmd_fuel)
    sub.add_parser("filings", help="получить свежие отчёты компаний из SEC EDGAR").set_defaults(func=cmd_filings)
    p = sub.add_parser("weekly", help="написать обзор текущей недели")
    p.add_argument("--force", action="store_true", help="написать сейчас, не дожидаясь выходных")
    p.set_defaults(func=cmd_weekly)
    for name, func, help_ in (
        ("digest", cmd_digest, "собрать и отправить дайджест"),
        ("run", cmd_run, "всё сразу: collect + score + digest"),
    ):
        p = sub.add_parser(name, help=help_)
        p.add_argument("--hours", type=int, default=24, help="за сколько часов брать новости")
        p.add_argument("--dry-run", action="store_true", help="вывести в консоль, не отправлять")
        p.set_defaults(func=func)
    for name, func, help_ in (
        ("brief", cmd_brief, "написать обзор дня на трёх языках"),
        ("events", cmd_events, "склеить новости об одном событии"),
        ("movers", cmd_movers, "объяснить движение лидеров дня по новостям о них"),
    ):
        p = sub.add_parser(name, help=help_)
        p.add_argument("--hours", type=int, default=24, help="за сколько часов брать новости")
        p.set_defaults(func=func)
    for name, func, help_ in (
        ("site", cmd_site, "собрать веб-страницу с новостями"),
        ("cards", cmd_cards, "собрать карточки для Instagram из готовых данных"),
        ("update", cmd_update, "всё для сайта: collect + prices + score + events + movers + brief + site + cards"),
    ):
        p = sub.add_parser(name, help=help_)
        p.add_argument("--hours", type=int, default=24, help="за сколько часов брать новости")
        p.add_argument("--out", default="site", help="папка для index.html")
        p.set_defaults(func=func)
    sub.add_parser("chat-id", help="показать chat_id для Telegram").set_defaults(func=cmd_chat_id)
    p = sub.add_parser("post", help="отправить пост в Telegram из готовых карточек")
    p.add_argument(
        "kind", choices=(*posts.KINDS, "due"),
        help="main — главное за день, term — термин дня, markets — рынки за день, "
             "due — то, что пора по расписанию и ещё не вышло",
    )
    p.add_argument("--to", default="", help="куда отправить вместо канала, например свой chat_id для проверки")
    p.add_argument("--lang", choices=site.LANGS, default="ru", help="язык поста")
    p.add_argument("--hours", type=int, default=24, help="за сколько часов брать данные")
    p.add_argument("--out", default="site", help="папка сайта, в которой лежат карточки")
    p.add_argument("--dry-run", action="store_true", help="вывести в консоль, не отправлять")
    p.set_defaults(func=cmd_post)
    p = sub.add_parser("reel", help="собрать ролик «термин дня» (тратит Claude и ElevenLabs, раз в день)")
    p.add_argument("--pending", action="store_true", help="только проверить: код 0 — сегодня ролик ещё предстоит собрать")
    p.add_argument("--to", default="", help="куда прислать ролик вместо TELEGRAM_OWNER_ID")
    p.add_argument("--out", default="site", help="папка сайта, в которой лежат карточки")
    p.set_defaults(func=cmd_reel)

    args = parser.parse_args()
    logging.basicConfig(level=logging.WARNING, format="%(message)s")
    cfg = load_config()
    conn = db.connect(cfg.db_path)
    try:
        args.func(cfg, conn, args)
    finally:
        conn.close()


if __name__ == "__main__":
    main()
