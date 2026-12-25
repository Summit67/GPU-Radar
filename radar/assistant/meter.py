"""Persistent, shared admission control. All periods use UTC."""

from django.conf import settings
from django.db import transaction
from django.db.models import Sum
from django.utils.crypto import salted_hmac
from django.utils.timezone import now

from radar.models import BudgetMonth, ChatTurn

DAY = 15_000_000
MONTH = 450_000_000
PER_VISITOR = 15
RATES = {"yandexgpt-5.1": 800, "yandexgpt/latest": 1200, "yandexgpt-5-pro": 1200}


def visitor(request):
    ip = request.headers.get("X-Real-IP") if settings.PROD else request.META.get("REMOTE_ADDR")
    return salted_hmac("chat:" + now().strftime("%Y-%m"), ip or "proxy").hexdigest()[:32]


def total(qs):
    return qs.aggregate(value=Sum("amount"))["value"] or 0


@transaction.atomic
def reserve(turn, body, model):
    if model not in RATES:
        turn.status = "unknown_rate"
        return False
    stamp = now()
    day = stamp.replace(hour=0, minute=0, second=0, microsecond=0)
    month = day.replace(day=1)
    BudgetMonth.objects.select_for_update().get_or_create(month=month.date())
    monthly = ChatTurn.objects.filter(time__gte=month, amount__gt=0)
    today = monthly.filter(time__gte=day)
    # Upper estimate from UTF-8 bytes, template overhead and output ceiling.
    bound = sum(len(m["content"].encode()) for m in body["messages"]) + 256 + body["max_tokens"]
    amount = bound * RATES[model]
    if today.filter(visitor=turn.visitor).count() >= PER_VISITOR:
        turn.status = "visitor_limit"
    elif total(today) + amount > DAY or total(monthly) + amount > MONTH:
        turn.status = "budget_limit"
    else:
        turn.time, turn.amount, turn.status = stamp, amount, "reserved"
        turn.save()
        return True
    return False


def settle(turn, model, usage):
    tokens = usage.get("total_tokens") if isinstance(usage, dict) else None
    if type(tokens) is int and 0 < tokens <= 1000000:
        turn.tokens = tokens
        turn.amount = tokens * RATES[model]
        turn.save(update_fields=["tokens", "amount"])
