import json
import re

from django.conf import settings
from django.core.paginator import InvalidPage, Paginator
from django.db import connection
from django.http import Http404, HttpResponse, HttpResponseBadRequest, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone, translation
from django.utils.html import escape
from django.views.decorators.csrf import ensure_csrf_cookie
from django.views.decorators.http import require_GET

from . import models as m
from .calc import ENGINES, num, pick, rental, vram
from .catalog import convert, filters, live, offers, recommend, target
from .interpret import enabled, provider_name

titles = {
    "": "GPU Radar",
    "offers": "Цены на аренду GPU|GPU rental prices",
    "compare": "Сравнение|Compare",
    "providers": "Провайдеры|Providers",
    "gpu": "Видеокарты|Graphics cards",
    "models": "AI-модели|AI models",
    "guides": "Гайды|Guides",
    "deals": "Акции|Deals",
    "about": "О проекте|About",
    "terms": "Условия использования|Terms",
    "contact": "Контакты|Contact",
    "privacy": "Конфиденциальность|Privacy",
    "affiliate-disclosure": "Партнёрские ссылки|Affiliate disclosure",
    "rental-calculator": "Калькулятор аренды|Rental calculator",
    "gpu-advisor": "Подбор GPU|GPU advisor",
    "vram-calculator": "Калькулятор VRAM|VRAM calculator",
}
tools = list(titles)[-3:]
classes = {"providers": m.Provider, "models": m.AIModel, "gpu": m.GPU, "guides": m.Article}


def records(key):
    qs = live(classes[key])
    if key == "guides":
        qs = qs.filter(deal__isnull=True)
    return qs


def deals():
    return (
        live(m.Deal)
        .filter(verified=True, expires__gt=timezone.now(), provider__status="published")
        .exclude(source="")
    )


def home(r):
    return redirect("/ru")


def health(r):
    with connection.cursor() as cur:
        cur.execute("SELECT 1")
    return JsonResponse({"ok": True})


def robots(r):
    return HttpResponse(
        "User-agent: *\nDisallow: /admin/\nDisallow: /go/\nDisallow: /api/\nSitemap: "
        + settings.SITE
        + "/sitemap.xml",
        content_type="text/plain",
    )


def sitemap(r):
    paths = ["", "/about"] + ["/tools/" + k for k in tools]
    for k in classes:
        if records(k).exists():
            paths += ["/" + k] + ["/" + k + "/" + x.slug for x in records(k)]
    if offers().filter(until__gt=timezone.now()).exists():
        paths.append("/offers")
    if deals().exists():
        paths.append("/deals")
    return HttpResponse(
        '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        + "".join(
            "<url><loc>" + escape(settings.SITE + "/" + lang + p) + "</loc></url>"
            for lang in ["ru", "en"]
            for p in paths
        )
        + "</urlset>",
        content_type="application/xml",
    )


def missing(r, exception=None):
    return render(r, "error.html", {"code": 404, "en": r.path.startswith("/en")}, status=404)


def failure(r):
    return render(r, "error.html", {"code": 500, "en": r.path.startswith("/en")}, status=500)


@require_GET
def go(r, slug):
    if set(r.GET) - {"offer", "from", "utm_source", "utm_medium", "utm_campaign"}:
        return HttpResponseBadRequest()
    p = get_object_or_404(live(m.Provider), slug=slug)
    url, partner = target(p)
    if not url:
        return HttpResponseBadRequest()
    offer = None
    if r.GET.get("offer"):
        if not re.fullmatch("[0-9]{1,15}", r.GET["offer"]):
            return HttpResponseBadRequest()
        offer = get_object_or_404(offers(), pk=r.GET["offer"], provider=p)
    path = r.GET.get("from", "")
    if not re.fullmatch(r"/(ru|en)(/[a-zA-Z0-9_-]+)*", path):
        path = ""

    def clean(k):
        return re.sub(r"[^\w. -]", "", r.GET.get(k, ""))[:70]

    m.Click.objects.create(
        provider=p,
        path=path[:160],
        offer=offer,
        affiliate=partner,
        channel=(clean("utm_source") + " " + clean("utm_medium")).strip(),
        campaign=clean("utm_campaign"),
    )
    response = redirect(url)
    response["Cache-Control"] = "no-store"
    return response


def paginate(d, items):
    return Paginator(items, num(d, "limit", 12, 1, 60, True)).page(num(d, "page", 1, 1, 100000, True))


def public(x):
    return dict(
        id=x.pk,
        provider=x.provider.slug,
        gpu=x.gpu.slug,
        vram=x.gpu.vram,
        count=x.count,
        price=x.price,
        currency=x.currency,
        cost=x.cost,
        money=x.money,
        kind=x.kind,
        unit=x.unit,
        region=x.region,
        available=x.available,
        stale=x.stale,
        payment=x.payment,
        ru=x.ru,
        en=x.en,
        fx=[dict(source=f.source, date=f.date, currency=f.currency, per_usd=f.per_usd) for f in x.fx],
        source=x.source,
        until=x.until,
        updated=x.updated,
        ram=x.ram,
        cpu=x.cpu,
        disk=x.disk,
    )


def api(r, key):
    try:
        if len(r.body) > 32000:
            raise ValueError("size")
        d = json.loads(r.body) if r.method == "POST" else r.GET
        if not isinstance(d, dict) or any(
            isinstance(v, (dict, list)) or len(str(v)) > 160 for v in d.values()
        ):
            raise ValueError("body")
        money = pick(d, "currency", ["USD", "EUR", "RUB", "GBP"])
        if r.method == "POST":
            if key == "calculators/rental":
                return JsonResponse(rental(d))
            if key == "calculators/vram":
                return JsonResponse(vram(d))
            if key == "advisor":
                result, rows = recommend(d, money)
                return JsonResponse(dict(result, offers=[public(x) for x in rows[:60]]))
        if r.method == "GET":
            if key == "offers":
                items = list(map(public, filters(d, money)))
            elif re.fullmatch("offers/[0-9]{1,15}", key):
                x = offers().filter(pk=key.split("/")[1]).first()
                if not x:
                    return JsonResponse({"error": "missing"}, status=404)
                return JsonResponse(
                    public(convert(x, money, {a.currency: a for a in m.Rate.objects.all()}))
                )
            elif key in ("providers", "gpus", "models"):
                fields = {
                    "providers": ["site"],
                    "gpus": ["vram", "form", "family", "source"],
                    "models": ["task", "params", "architecture", "source"],
                }
                items = records("gpu" if key == "gpus" else key).values(
                    "slug", "name", "ru", "en", *fields[key]
                )
            else:
                return JsonResponse({"error": "missing"}, status=404)
            pg = paginate(d, items)
            return JsonResponse(dict(total=pg.paginator.count, items=list(pg)))
        return JsonResponse({"error": "missing"}, status=404)
    except (ValueError, TypeError, ArithmeticError, RecursionError, InvalidPage):
        return JsonResponse({"error": "invalid_input"}, status=400)


def decorate(items, lang):
    for x in items:
        x.title = x.title_en if lang == "en" and hasattr(x, "title_en") else x.name
        x.body = getattr(x, lang) or (
            "Перевод пока недоступен" if lang == "ru" else "Translation unavailable"
        )
        if isinstance(x, m.Provider):
            x.partner = target(x)[1]
    return items


@ensure_csrf_cookie
@require_GET
def page(r, lang, page="", slug=None):
    en = lang == "en"
    translation.activate(lang)

    def tr(s):
        return s.split("|")[-1 if en else 0]

    if page == "tools" and slug in tools:
        page, slug = slug, None
    elif page not in titles or page in tools or slug and page not in classes:
        raise Http404
    path = r.path[3:].rstrip("/")
    d = r.GET.copy()
    currency = d.pop("cur", [r.COOKIES.get("currency", "USD")])[-1]
    if currency not in dict(m.CURRENCIES):
        currency = "USD"
    alt = ("/ru" if en else "/en") + path + ("?" + d.urlencode() if d else "")
    title = tr(titles[page])
    config = m.Config.objects.first()
    ctx = dict(
        en=en,
        lang=lang,
        base="/" + lang,
        alt=alt,
        path=path,
        page=page,
        currency=currency,
        currencies=dict(m.CURRENCIES),
        d=d,
        config=config,
        site=settings.SITE,
        hasdeals=deals().exists(),
        noindex=bool(r.GET)
        or page in ["terms", "contact", "privacy", "affiliate-disclosure", "compare"],
        tasks=["llm", "image", "video", "train", "render", "tune"],
        kinds=dict(m.TYPES),
        units=dict(m.UNITS),
        engines=ENGINES,
    )
    ctx.update(
        gpus=records("gpu"), providers=records("providers"), models=records("models").filter(task="llm")
    )
    rows = []
    template = "content.html"
    try:
        if any(len(value) > 160 for value in d.values()):
            raise ValueError("length")
        if page in ("privacy", "terms", "affiliate-disclosure", "about", "contact"):
            info = live(m.Info).filter(slug=page).first()
            if info:
                ctx["custom"] = getattr(info, lang)
        if page == "":
            template = "home.html"
            ctx["ai_available"] = enabled()
            ctx["ai_provider"] = provider_name()
        elif page in classes:
            items = records(page)
            if slug:
                x = get_object_or_404(items, slug=slug)
                decorate([x], lang)
                ctx.update(item=x, description=getattr(x, "seo_" + lang) or x.body[:155])
                title = x.title
                if page == "providers":
                    ctx["guide"] = records("guides").filter(slug=x.slug + "-start").first()
                if page in ("providers", "gpu"):
                    rows = filters(
                        {},
                        currency,
                        offers().filter(**{"provider" if page == "providers" else "gpu": x}),
                    )
                if page == "models" and x.task == "llm" and x.params:
                    ctx["result"] = vram(dict(model=x.slug))
                    rows = filters(
                        {"vram": ctx["result"]["recommended"], "count": 1},
                        currency,
                        offers().filter(available="yes"),
                    )[:6]
            else:
                ctx["items"] = decorate(items, lang)
                if not items:
                    ctx["noindex"] = True
        elif page == "deals":
            ctx["items"] = decorate(deals().select_related("provider", "provider__affiliate"), lang)
            for deal in ctx["items"]:
                deal.partner = target(deal.provider)[1]
            ctx["noindex"] = not ctx["items"]
        elif page in ("offers", "compare"):
            template = "offers.html"
            ctx.update(
                families=records("gpu").order_by("family").values_list("family", flat=True).distinct(),
                regions=offers()
                .exclude(region="")
                .order_by("region")
                .values_list("region", flat=True)
                .distinct(),
            )
            if page == "compare":
                ids = list(dict.fromkeys(i for i in d.get("ids", "").split(",") if i))
                if len(ids) > 4 or any(not re.fullmatch("[0-9]{1,15}", i) for i in ids):
                    raise ValueError("ids")
                rows = filters({"expired": "1"}, currency, offers().filter(pk__in=ids))
                for x in rows:
                    group = [a.cost for a in rows if a.comparable and a.kind == x.kind]
                    x.best = x.comparable and len(group) > 1 and x.cost == min(group)
            else:
                if d.get("q", "").strip():
                    q = d["q"].strip()
                    ctx["matches"] = [
                        (k, x)
                        for k in ["models", "providers", "gpu"]
                        for x in records(k).filter(name__icontains=q)[:6]
                    ]
                pg = paginate(d, filters(d, currency))
                params = d.copy()
                params.pop("page", None)
                ctx.update(pg=pg, params=params.urlencode())
                rows = list(pg)
                if not rows:
                    ctx["noindex"] = True
        elif page in tools:
            template = "tool.html"
            if page == "rental-calculator":
                ctx["options"] = (
                    offers()
                    .filter(until__gt=timezone.now(), price__isnull=False, available="yes")
                    .exclude(unit="instance-month")
                )
                if d.get("offer"):
                    o = get_object_or_404(ctx["options"], pk=num(d, "offer", integer=True))
                    d.update(
                        dict(rate=str(o.price), currency=o.currency, count=str(o.count), unit=o.unit)
                    )
                    ctx["selected"] = o
                if "rate" in d:
                    ctx["bill"] = rental(d)
            elif "run" in d:
                if page == "gpu-advisor":
                    ctx["result"], rows = recommend(d, currency)
                else:
                    ctx["result"] = vram(d)
                ctx["suggestions"] = [
                    (
                        n,
                        records("gpu")
                        .filter(vram__gte=ctx["result"][n])
                        .order_by("vram", "id")
                        .first(),
                    )
                    for n in ("minimum", "recommended", "headroom")
                    if n in ctx["result"]
                ]
    except (ValueError, ArithmeticError, InvalidPage) as e:
        field = str(e) if not isinstance(e, InvalidPage) else "page"
        ctx.update(error=field if re.fullmatch("[a-z_]+", field) else "input", noindex=True)
    for x in rows:
        x.body = getattr(x, lang)
    ctx.update(title=title, rows=rows)
    canonical = settings.SITE + "/" + lang + path
    schema = {"@context": "https://schema.org", "@type": "WebPage", "name": title, "url": canonical}
    if not page:
        schema["publisher"] = {"@type": "Organization", "name": "GPU Radar", "url": settings.SITE}
    if page == "guides" and slug:
        schema.update({"@type": "Article", "headline": title, "articleBody": ctx["item"].body})
    if page:
        schema["breadcrumb"] = {
            "@type": "BreadcrumbList",
            "itemListElement": [
                {
                    "@type": "ListItem",
                    "position": 1,
                    "name": "GPU Radar",
                    "item": settings.SITE + "/" + lang,
                },
                {"@type": "ListItem", "position": 2, "name": title, "item": canonical},
            ],
        }
    ctx["schema"] = json.dumps(schema, ensure_ascii=False).replace("<", "\\u003c")
    response = render(r, template, ctx, status=400 if ctx.get("error") else 200)
    if "cur" in r.GET:
        response.set_cookie(
            "currency", currency, max_age=31536000, samesite="Lax", secure=settings.PROD
        )
    return response

