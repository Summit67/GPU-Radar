from datetime import datetime, time, timedelta, timezone
from decimal import Decimal

from django.db import transaction
from django.utils.timezone import now

from radar.assistant.meter import total
from radar.integrations.progress import ready
from radar.models import GPU, ChatTurn, Click, DailyReport, Deal, Offer, PriceHistory, Review, SyncRun

MSK = timezone(timedelta(hours=3))


def amount(value):
    return "нет цены" if value is None else format(Decimal(value).normalize(), "f")


def date(value):
    return value.astimezone(MSK).strftime("%d.%m.%Y %H:%M")


def describe(row):
    data, old = row.after, row.before
    lines = [f"№{row.pk} · {row.get_kind_display()} · {row.provider}", f"{row.origin} · {row.key}"]
    if row.kind == "offer":
        gpu = GPU.objects.get(pk=data["gpu_id"])
        lines.append(
            f"{data['count']} × {gpu.name} · {data['region'] or 'регион не указан'} · {data['kind']}"
        )

        def rate(d):
            return f"{amount(d['price'])} {d['currency']} / {dict(Offer._meta.get_field('unit').choices)[d['unit']]}"

        lines.append(("Было: " + rate(old)) if old else "Новый тариф")
        lines.append("Предложено: " + rate(data))
        if (
            old
            and all(
                data[k] == old[k] for k in ("unit", "currency", "count", "gpu_id", "region", "kind")
            )
            and old["price"]
            and Decimal(old["price"])
            and data["price"]
        ):
            lines.append(
                f"Изменение: {(Decimal(data['price']) / Decimal(old['price']) - 1) * 100:+.2f}%"
            )
        lines.append("Тариф до " + date(datetime.fromisoformat(data["until"])) + " МСК")
    else:
        lines.append(data["name"])
        lines.append("Акция до " + date(datetime.fromisoformat(data["expires"])) + " МСК")
    lines.append(
        "Статус после решения: " + dict(Offer._meta.get_field("status").choices)[data["status"]]
    )
    if data.get("ru"):
        lines.append(data["ru"][:650])
    if old:
        labels = {
            f.attname: str(f.verbose_name)
            for f in (Offer if row.kind == "offer" else Deal)._meta.concrete_fields
        }
        for k, v in data.items():
            if old[k] != v and k not in ("price", "updated", "checked"):
                lines.append(f"{labels[k]}: {str(old[k])[:120]} → {str(v)[:120]}")
    lines.append(
        "Перепроверю данные API перед публикацией."
        if row.origin == "API"
        else "Сверьте условия по ссылке вручную."
    )
    lines.append(f"Решение до {date(row.deadline)} МСК")
    return "\n".join(lines)[:3900]


def history():
    rows = PriceHistory.objects.select_related("provider")[:10]
    lines = ["Последние изменения опубликованных цен · МСК"]
    for r in rows:
        before = amount(r.previous) if r.previous is not None else "—"
        lines.append(
            f"{date(r.time)} · {r.provider} · {r.code} · {r.gpu} {r.region}\n{before} → {amount(r.current)} {r.currency} / {r.unit}"
        )
    return (
        "\n\n".join(lines)[:4000]
        if len(lines) > 1
        else "История пока пуста. Здесь появятся опубликованные цены."
    )


def report(day):
    start = datetime.combine(day, time.min, tzinfo=MSK)
    end = start + timedelta(days=1)

    def during(model):
        return model.objects.filter(time__gte=start, time__lt=end)

    decisions = Review.objects.filter(decided__gte=start, decided__lt=end)
    turns = during(ChatTurn)
    runs = during(SyncRun)
    prices = during(PriceHistory)
    changes = list(
        prices.filter(previous__isnull=False, current__isnull=False).values_list("previous", "current")
    )
    return "\n".join(
        [
            f"GPU Radar · {day:%d.%m.%Y} · МСК",
            f"Проверено провайдеров через API: {runs.filter(result='ok').values('provider').distinct().count()}",
            f"Ошибок обновления: {runs.exclude(result__in=['ok', 'disabled / manual']).count()}",
            f"Поступило заявок: {during(Review).count()}",
            f"Подтверждено тарифов: {decisions.filter(kind='offer', state='approved').count()} · акций: {decisions.filter(kind='deal', state='approved').count()}",
            f"Цены снизились: {sum(a > b for a, b in changes)} · выросли: {sum(a < b for a, b in changes)}",
            f"Отклонено: {decisions.filter(state='rejected').count()} · устарело: {decisions.filter(state='stale').count()}",
            f"Диалогов: {turns.values('dialog').distinct().count()} · сообщений: {turns.count()}",
            f"Расходы ИИ с резервом: {total(turns) / 1000000:.4f} ₽",
            f"Партнёрских переходов: {during(Click).filter(affiliate=True).count()}",
            f"Порог для заявки на выплаты достигнут: {ready().count()} · /partners",
            "",
            f"Сейчас ожидают решения: {Review.objects.filter(state='pending', deadline__gt=now()).count()} · /pending",
            f"Действующих акций: {Deal.objects.filter(verified=True, status='published', provider__status='published', expires__gt=now()).count()}",
        ]
    )


@transaction.atomic
def daily(hour, send):
    current = now().astimezone(MSK)
    if current.hour < hour:
        return
    day = current.date() - timedelta(days=1)
    record, _ = DailyReport.objects.select_for_update().get_or_create(day=day)
    if not record.sent:
        send(report(day))
        record.sent = current
        record.save(update_fields=["sent"])
