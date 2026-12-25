"""Affiliate qualification is reported by the owner, independently of site traffic."""

from django.db import transaction
from django.db.models import F
from django.utils import timezone

from radar.models import Affiliate


def summary(item):
    if item.cash_active:
        return "Денежные выплаты подключены"
    if not item.customer_goal:
        return "Цель не задана"
    if item.qualified is None:
        return f"Нет данных · цель {item.customer_goal}"
    if item.reached:
        return "Порог достигнут · проверьте кабинет"
    return f"Осталось {item.customer_goal - item.qualified} · {item.qualified * 100 // item.customer_goal}%"


def bar(item):
    if item.customer_goal and item.qualified is not None:
        n = min(10, item.qualified * 10 // item.customer_goal)
        return "▰" * n + "▱" * (10 - n) + f"  {item.qualified} / {item.customer_goal}"
    return ""


def overview():
    lines = ["Партнёрские программы · подтверждённые клиенты"]
    for a in (
        Affiliate.objects.filter(provider__status="published")
        .select_related("provider")
        .order_by("provider__name")
    ):
        if a.customer_goal or a.cash_active:
            lines.append("\n".join(filter(None, [a.provider.name, bar(a), summary(a)])))
    if len(lines) == 1:
        lines.append("В карточке программы задайте цель по клиентам.")
    lines.append("Выберите программу. Счётчики обновляются вручную по данным партнёра.")
    return "\n\n".join(lines)[:3900]


def details(a):
    lines = [a.provider.name, bar(a), summary(a), a.qualification]
    if a.progress_at:
        lines.append(f"Обновлено {a.progress_at:%d.%m.%Y %H:%M} UTC")
    if a.customer_goal and not a.cash_active:
        lines.append(
            f"Для обновления отправьте /progress {a.provider.slug} N\nЗамените N общим числом клиентов из кабинета, выполнивших условие."
        )
    elif not a.cash_active:
        lines.append("Настройте порог в админке, если программа требует определённое число клиентов.")
    return "\n".join(filter(None, lines))


def ready():
    return Affiliate.objects.filter(
        provider__status="published",
        customer_goal__isnull=False,
        qualified__gte=F("customer_goal"),
        cash_active=False,
    )


@transaction.atomic
def update_count(text):
    args = text.split()
    if len(args) != 3 or not args[2].isascii() or not args[2].isdigit() or len(args[2]) > 9:
        return "Формат: /progress код N. Укажите общее число подтверждённых клиентов. Коды доступны в /partners."
    a = (
        Affiliate.objects.select_for_update()
        .select_related("provider")
        .filter(provider__status="published", provider__slug=args[1].lower())
        .first()
    )
    if not a or not a.customer_goal or a.cash_active:
        return "Проверьте код программы и активную цель в /partners."
    a.qualified = int(args[2])
    a.save(update_fields=["qualified"])
    return "Сохранено по вашим данным.\n" + details(a)


def notify(send):
    for pk in ready().filter(reminded_at=None).values_list("pk", flat=True):
        with transaction.atomic():
            a = ready().select_for_update().filter(pk=pk, reminded_at=None).first()
            if a is None:
                continue
            message = (
                f"🎯 {a.provider.name} · порог достигнут\n{bar(a)}\n{a.qualification}\n\n"
                "Проверьте приглашение или подайте заявку на денежные выплаты в кабинете партнёра. "
                "После одобрения отметьте «Денежные выплаты уже подключены» в админке GPU Radar."
            )
            send(a, message)
            a.reminded_at = timezone.now()
            a.save(update_fields=["reminded_at"])
