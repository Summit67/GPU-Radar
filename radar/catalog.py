from decimal import Decimal
from urllib.parse import urlencode

from django.core.exceptions import ValidationError
from django.db.models import Q
from django.utils.timezone import now

from radar import models as m
from radar.calculators.calc import advisor, num, pick


def live(cls):
    return cls.objects.filter(status="published").order_by("id")


def offers():
    return (
        live(m.Offer)
        .filter(gpu__status="published", provider__status="published")
        .select_related("provider", "gpu", "provider__affiliate")
    )


def target(provider):
    a = getattr(provider, "affiliate", None)
    partner = bool(a and a.approved and a.proof and a.checked and (not a.expires or a.expires > now()))
    url = a.target if partner else provider.site
    try:
        if partner:
            m.referral_url(url)
        else:
            m.allowed(url)
        if not m.referral_domain(provider, url):
            raise ValidationError("domain")
    except (ValueError, ValidationError):
        return None, False
    return url, partner


def convert(x, currency, rates):
    x.partner = target(x.provider)[1]
    x.total = x.count * x.gpu.vram
    x.cost = x.price
    if x.cost is not None and x.unit == "gpu-hour":
        x.cost *= x.count
    x.fx = []
    x.money = x.currency
    if currency != x.currency and x.cost is not None:
        x.fx = [rates[c] for c in (x.currency, currency) if c in rates]
        if len(x.fx) == sum(c != "USD" for c in (x.currency, currency)):
            x.cost = (
                x.cost
                * (rates[currency].per_usd if currency != "USD" else 1)
                / (rates[x.currency].per_usd if x.currency != "USD" else 1)
            )
            x.money = currency
        else:
            x.fx = []
    x.monthly = x.unit == "instance-month"
    x.ready = x.available == "yes" and not x.stale and x.cost is not None
    x.comparable = x.ready and x.money == currency and not x.monthly
    return x


def filters(d, currency, qs=None):
    qs = offers() if qs is None else qs
    for k, options in [
        ("kind", m.TYPES),
        ("original", m.CURRENCIES),
        ("unit", m.UNITS),
        ("available", m.choices("yes no unknown")),
    ]:
        if d.get(k) and d[k] not in dict(options):
            raise ValueError(k)
    if not d.get("expired"):
        qs = qs.filter(until__gt=now())
    if any(len(str(v)) > 160 for v in d.values()):
        raise ValueError("length")
    for key, field in dict(
        gpu="gpu__slug",
        family="gpu__family",
        region="region__iexact",
        provider="provider__slug",
        kind="kind",
        available="available",
        original="currency",
        payment="payment__icontains",
        unit="unit",
    ).items():
        if d.get(key):
            qs = qs.filter(**{field: d[key]})
    if d.get("q"):
        q = d["q"].strip()
        qs = qs.filter(
            Q(gpu__name__icontains=q) | Q(provider__name__icontains=q) | Q(gpu__family__icontains=q)
        )
    for key in ["vram", "count", "cpu", "ram", "disk"]:
        if d.get(key):
            qs = qs.filter(
                **{
                    ("gpu__vram" if key == "vram" else key) + ("__gte" if key != "count" else ""): num(
                        d, key, lo=1 if key == "count" else 0, integer=True
                    )
                }
            )
    low = num(d, "min", 0)
    high = num(d, "max", 10**9)
    if low > high:
        raise ValueError("min")
    rates = {x.currency: x for x in m.Rate.objects.all()}
    rows = [convert(x, currency, rates) for x in qs]
    if d.get("min") or d.get("max"):
        rows = [
            x
            for x in rows
            if x.money == currency and not x.monthly and x.cost is not None and low <= x.cost <= high
        ]
    sort = pick(d, "sort", ["price", "vram", "fresh"])

    def rank(x):
        metric = {"price": x.cost or Decimal(0), "vram": -x.gpu.vram, "fresh": -x.updated.timestamp()}[
            sort
        ]
        return (
            x.stale,
            not x.ready,
            not x.comparable,
            x.kind if sort == "price" else "",
            x.money if sort == "price" else "",
            metric,
            x.pk,
        )

    return sorted(rows, key=rank)


def recommend(d, currency):
    result = advisor(d)
    hours = num(d, "duration", 1, 0.001, 100000)
    budget = num(d, "budget") if d.get("budget") not in (None, "") else None
    args = dict(
        vram=result["recommended"],
        count=result.get("parts", 1),
        region=d.get("region"),
        kind=pick(d, "kind", ["on-demand", "spot", "reserved", "dedicated"]),
    )
    rows = [
        x
        for x in filters(args, currency)
        if x.comparable and (budget is None or x.cost * hours <= budget)
    ]
    for x in rows:
        x.estimate = x.cost * hours
    result["query"] = urlencode({k: v for k, v in args.items() if v})
    return result, rows
