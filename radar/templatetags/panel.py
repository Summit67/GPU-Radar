from django import template
from django.utils import timezone

from radar import models as m
from radar.assistant import meter
from radar.integrations import partners

register = template.Library()
GROUPS = [
    ("Партнёрство", ["affiliate", "conversion", "click"]),
    ("Каталог", ["provider", "gpu", "aimodel", "offer", "rate"]),
    ("Мониторинг и обновления", ["review", "pricehistory", "dailyreport", "integration", "syncrun"]),
    ("Публикации", ["article", "deal", "info"]),
    ("Управление", ["config", "user", "group", "logentry"]),
]


@register.simple_tag(takes_context=True)
def sections(context):
    accessible = {
        model["object_name"].lower(): model
        for app in context["available_apps"]
        for model in app["models"]
        if model["admin_url"]
    }
    return [
        (title, [accessible[k] for k in keys if k in accessible])
        for title, keys in GROUPS
        if any(k in accessible for k in keys)
    ]


@register.simple_tag(takes_context=True)
def summary(context):
    user = context["user"]
    out = {}
    if user.has_perm("radar.view_affiliate"):
        out["partners"] = partners.counts()
    if user.has_perm("radar.view_offer"):
        out["fresh"] = m.Offer.objects.filter(
            status="published",
            provider__status="published",
            gpu__status="published",
            until__gt=timezone.now(),
        ).count()
    if user.has_perm("radar.view_click"):
        out["hits"] = m.Click.objects.filter(affiliate=True, time__gte=partners.month_start()).count()
    if user.has_perm("radar.view_conversion"):
        out["earnings"] = [
            partners.amount(r["value"], r["currency"])
            for r in partners.earnings(m.Conversion.objects.all())
        ]
    if user.is_superuser:
        turns = m.ChatTurn.objects.filter(time__gte=partners.month_start())
        out["turns"] = turns.count()
        out["spent"] = meter.total(turns) / 1000000
    return out
