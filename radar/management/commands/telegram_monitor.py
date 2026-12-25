"""Private, owner-only Telegram interface. Never log request URLs or updates."""

import json
import os
import time
from datetime import timedelta
from http.client import HTTPSConnection

from django.core.management.base import BaseCommand, CommandError
from django.db import close_old_connections
from django.utils.timezone import now

from radar.integrations import progress
from radar.integrations.reports import MSK, daily, describe, history, report
from radar.integrations.reviews import decide, expire
from radar.integrations.sources import LABELS, SOURCES
from radar.models import Affiliate, Deal, Offer, Provider, Review


def api(method, **params):
    conn = HTTPSConnection("api.telegram.org", timeout=35)
    try:
        conn.request(
            "POST",
            "/bot" + os.environ["TELEGRAM_BOT_TOKEN"] + "/" + method,
            json.dumps(params).encode(),
            {"Content-Type": "application/json"},
        )
        response = conn.getresponse()
        result = json.load(response)
        if not result.get("ok"):
            raise RuntimeError("Telegram API error")
        return result["result"]
    finally:
        conn.close()


def button(label, action):
    return {"text": label, "callback_data": action}


def partner_buttons(item):
    rows = [[button("Все программы", "/partners")]]
    if item.signup and item.signup.startswith("https://"):
        rows.insert(0, [{"text": "Кабинет партнёра", "url": item.signup}])
    if item.program and item.program.startswith("https://"):
        rows.insert(0, [{"text": "Условия программы", "url": item.program}])
    return rows


def partner_alerts(owner):
    progress.notify(lambda item, text: send(owner, text, partner_buttons(item)))


def send(owner, text, buttons):
    return api(
        "sendMessage",
        chat_id=owner,
        text=text,
        reply_markup={"inline_keyboard": buttons},
        link_preview_options={"is_disabled": True},
    )


def card(owner, row):
    buttons = []
    if row.after["source"]:
        buttons.append([{"text": "Открыть источник", "url": row.after["source"]}])
    buttons.extend(
        [
            [button("✅ Подтвердить", f"approve:{row.pk}"), button("❌ Отклонить", f"reject:{row.pk}")],
            [button("⏳ Позже", f"later:{row.pk}")],
        ]
    )
    send(owner, describe(row), buttons)
    Review.objects.filter(pk=row.pk).update(notified=now())


def dispatch(owner, hour):
    expire()
    for row in Review.objects.filter(state="pending", notified=None).order_by("pk")[:3]:
        card(owner, row)
        time.sleep(1.1)


def send_report(owner, hour):
    daily(
        hour,
        lambda text: send(
            owner, text, [[button("Согласования", "/pending"), button("История цен", "/history")]]
        ),
    )


def pending(owner, after):
    rows = list(
        Review.objects.filter(state="pending", deadline__gt=now(), pk__gt=after).order_by("pk")[:6]
    )
    buttons = [[button(f"№{r.pk} · {r.provider} · {r.key}"[:60], f"view:{r.pk}")] for r in rows[:5]]
    if len(rows) > 5:
        buttons.append([button("Далее", f"page:{rows[4].pk}")])
    buttons.append([button("Обновить", "/pending")])
    return send(owner, "Выберите заявку для проверки." if rows else "Нет ожидающих заявок.", buttons)


def reply(owner, action):
    buttons = [[button("Источники", "/sources"), button("Статус", "/status")]]
    buttons.append([button("Партнёрские программы", "/partners")])
    buttons.append(
        [button("Согласования", "/pending"), button("История", "/history"), button("Сводка", "/report")]
    )
    published = Provider.objects.filter(status="published")
    sources = (
        {name: SOURCES[name] for name in published.values_list("name", flat=True) if name in SOURCES}
        if action in ("/sources", "/status") or action.startswith("source:")
        else {}
    )
    if action == "/pending":
        return pending(owner, 0)
    if action == "/partners":
        text = progress.overview()
        items = [
            button(a.provider.name, f"partner:{a.pk}")
            for a in Affiliate.objects.filter(provider__status="published")
            .select_related("provider")
            .order_by("provider__name")
        ]
        buttons = [items[i : i + 2] for i in range(0, len(items), 2)]
    elif action.startswith("partner:") and action[8:].isdigit() and len(action) < 26:
        item = (
            Affiliate.objects.filter(provider__status="published")
            .select_related("provider")
            .filter(pk=int(action[8:]))
            .first()
        )
        if not item:
            return reply(owner, "/partners")
        text = progress.details(item)
        buttons = partner_buttons(item)
    elif action == "/history":
        text = history()
    elif action == "/report":
        text = report(now().astimezone(MSK).date() - timedelta(days=1))
    elif action == "/test":
        text = "Учебная проверка · Выберите решение. Тарифы и акции не изменятся."
        buttons = [[button("Подтвердить", "demo:yes"), button("Отклонить", "demo:no")]]
    elif action == "/sources":
        text = "Выберите провайдера. Это справочник источников, а не лента актуальных скидок."
        items = [button(name, "source:" + name) for name in sources]
        buttons = [items[i : i + 2] for i in range(0, len(items), 2)] + [[button("Статус", "/status")]]
    elif action.startswith("source:") and action[7:] in sources:
        name = action[7:]
        row = sources[name]
        text = name + "\n\n" + row["note"]
        if not row["news"]:
            text += "\nОтдельный источник акций не подтверждён."
        buttons = [
            [{"text": label, "url": row[k]}] for k, label in LABELS.items() if row.get(k)
        ] + buttons
    elif action == "/status":
        text = (
            f"GPU Radar · база доступна\nПровайдеров в каталоге: {published.count()}"
            f"\nТарифов в базе: {Offer.objects.count()}\nАкций в базе: {Deal.objects.count()}"
            f"\nСправочник источников: {len(sources)}\n\nОжидают решения: {Review.objects.filter(state='pending', deadline__gt=now()).count()}. Автоматический сбор пока не подключён."
        )
    else:
        text = (
            "GPU Radar · личный чат подключён.\n\n/partners — прогресс партнёрок\n/status — проверить связь с базой\n"
            "/sources — где сверять цены и акции провайдеров\n\n/pending — заявки на согласование\n/history — цены\n/report — сводка за вчера\n/test — учебная проверка"
        )
    return api(
        "sendMessage",
        chat_id=owner,
        text=text,
        reply_markup={"inline_keyboard": buttons},
        link_preview_options={"is_disabled": True},
    )


def handle(owner, update):
    callback = update.get("callback_query")
    msg = (callback or update).get("message", {})
    chat = msg.get("chat", {})
    if (
        chat.get("type") != "private"
        or chat.get("id") != owner
        or (callback or msg).get("from", {}).get("id") != owner
    ):
        return
    if callback:
        api("answerCallbackQuery", callback_query_id=callback["id"])
        action = callback.get("data", "")
        op, _, value = action.partition(":")
        if op == "demo":
            return send(
                owner,
                "Тест пройден. Вы выбрали «"
                + ("Подтвердить" if value == "yes" else "Отклонить")
                + "». Каталог не изменён.",
                [[button("Согласования", "/pending")]],
            )
        if (
            op in {"view", "approve", "reject", "later", "page"}
            and value.isascii()
            and value.isdecimal()
            and len(value) < 19
        ):
            pk = int(value)
            if op == "page":
                return pending(owner, pk)
            if op == "view":
                row = Review.objects.filter(pk=pk, state="pending", deadline__gt=now()).first()
                if row:
                    return card(owner, row)
                return pending(owner, 0)
            if op == "later":
                return send(
                    owner,
                    "Вернуться к действующим заявкам можно через /pending.",
                    [[button("Заявки", "/pending")]],
                )
            result = decide(pk, op == "approve")
            send(
                owner,
                f"№{pk} · {result}",
                [[button("Заявки", "/pending"), button("История", "/history")]],
            )
            if not Review.objects.filter(pk=pk, state="pending").exists() and msg.get("message_id"):
                api(
                    "editMessageReplyMarkup",
                    chat_id=owner,
                    message_id=msg["message_id"],
                    reply_markup={"inline_keyboard": []},
                )
            return
    else:
        action = msg.get("text", "").partition(" ")[0].partition("@")[0]
        if action == "/progress":
            return send(
                owner,
                progress.update_count(msg["text"]),
                [[button("Партнёрские программы", "/partners")]],
            )
        if not action.startswith("/"):
            return
    reply(owner, action)


class Command(BaseCommand):
    help = "Обрабатывать команды владельца в личном чате GPU Radar"

    def handle(self, **kwargs):
        user = os.getenv("TELEGRAM_OWNER_ID", "")
        if not os.getenv("TELEGRAM_BOT_TOKEN") or not user:
            self.stdout.write("Telegram disabled")
            return
        if not user.isdecimal() or int(user) <= 0:
            raise CommandError("Invalid owner")
        owner = int(user)
        hour = int(os.getenv("TELEGRAM_REPORT_HOUR", "9"))
        if not 0 <= hour <= 23:
            raise CommandError("Invalid report hour")
        offset = 0
        ready = False
        while True:
            try:
                if not ready:
                    if api("getWebhookInfo").get("url"):
                        raise CommandError("Telegram webhook already configured")
                    api(
                        "setMyCommands",
                        scope={"type": "chat", "chat_id": owner},
                        commands=[
                            {"command": "partners", "description": "Прогресс партнёрских программ"},
                            {"command": "progress", "description": "Обновить общее число клиентов"},
                            {"command": "pending", "description": "Заявки на согласование"},
                            {"command": "history", "description": "История цен"},
                            {"command": "report", "description": "Сводка за вчера"},
                            {"command": "test", "description": "Проверить кнопки без публикации"},
                            {"command": "status", "description": "Статус каталога"},
                            {"command": "sources", "description": "Цены и акции провайдеров"},
                        ],
                    )
                    self.stdout.write("Telegram ready")
                    ready = True
                close_old_connections()
                try:
                    partner_alerts(owner)
                except Exception as exc:
                    self.stderr.write("Partner notification retry: " + type(exc).__name__)
                try:
                    dispatch(owner, hour)
                except Exception as exc:
                    self.stderr.write("Dispatch retry: " + type(exc).__name__)
                try:
                    send_report(owner, hour)
                except Exception as exc:
                    self.stderr.write("Report retry: " + type(exc).__name__)
                events = api(
                    "getUpdates",
                    offset=offset,
                    timeout=10,
                    allowed_updates=["message", "callback_query"],
                )
                close_old_connections()
                for event in events:
                    offset = event["update_id"] + 1
                    handle(owner, event)
                    self.stdout.write("Update processed")
            except CommandError:
                raise
            except Exception as exc:
                self.stderr.write("Telegram retry: " + type(exc).__name__)
                time.sleep(10)
