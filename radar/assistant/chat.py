import json
import re
import uuid
from datetime import datetime, timezone
from urllib.parse import urlencode

from django.conf import settings
from django.core import signing
from django.http import JsonResponse
from django.views.decorators.http import require_POST

from radar.assistant import interpret, meter
from radar.calculators.calc import advisor, num, rental
from radar.catalog import filters, live, target
from radar.integrations import vast
from radar.models import GPU, AIModel, Article, ChatTurn, Provider


def reply(data, visitor="internal"):
    lang = data.get("lang", "ru")
    if lang not in ("ru", "en"):
        raise ValueError

    def tr(ru, en):
        return en if lang == "en" else ru

    text = data.get("message", "")
    if not isinstance(text, str) or not 0 < len(text.strip()) <= 600:
        raise ValueError
    t = text.strip().lower()
    state = signing.loads(data["state"], salt="gpu-chat", max_age=3600) if data.get("state") else {}
    base = "/" + lang
    money = data.get("currency", "USD")
    if money not in interpret.CODES:
        raise ValueError
    state.setdefault("currency", money)
    field = state.pop("ask", "")
    dialog = state.setdefault("dialog", uuid.uuid4().hex)
    turn = ChatTurn(visitor=visitor, dialog=dialog)
    advice = ""
    memory = state.pop("recent_turns", [])
    links = []
    quotes = []
    checked_at = None
    notice = ""

    def action(label, path):
        links.append(dict(label=label, url=base + path))

    def answer(body, ask="", choices=()):
        state["ask"] = ask
        turn.task = state.get("task", "")
        turn.providers = [
            a["url"].split("/")[2].split("?")[0] for a in links if a["url"].startswith("/go/")
        ]
        turn.gpu = state.get("gpu", "") or next(
            (a["url"].split("/")[-1] for a in links if "/gpu/" in a["url"]), ""
        )
        turn.save()
        if advice:
            body = advice + "\n\n" + body
        return dict(
            message=body,
            choices=choices,
            links=links,
            quotes=quotes,
            checked_at=checked_at,
            notice=notice,
            state=signing.dumps(state, salt="gpu-chat", compress=True),
        )

    values = interpret.local(t)
    ai_on = interpret.enabled()
    if ai_on and memory:
        state["recent_turns"] = memory
    simple = field and re.fullmatch(
        r"(?:давай |пусть |use )?\d+(?:[.,]\d+)?\s*(?:бит[аы]?|bits?|gb|гб|[bб]|часа?|ч|hours?)?[.!]?",
        t,
    )
    task = data.get("task")
    refresh = t in ("обновить цены", "refresh prices") and state.get("task")
    simple_gpu = re.fullmatch(
        r"(?:(?:найди|покажи|find|show)\s+)?(?:\d{1,2}\s*(?:gpu|[xх×])\s*)?"
        r"rtx\s*\d{4}(?:\s+(?:на |for )?\d+\s*(?:час(?:а|ов)?|ч|hours?|h))?[.?!]?",
        t,
    )
    if refresh:
        values = {}
    elif simple_gpu and not task:
        values["task"] = "cost"
    elif task:
        if task not in interpret.TASKS:
            raise ValueError
        values["task"] = task
    elif ai_on and simple:
        notice = tr("Уточнение учтено без обращения к ИИ", "Updated locally without an AI request")
    elif ai_on:
        context = {k: v for k, v in state.items() if k not in ("dialog", "recent_turns")}
        context.update(asked=field, recent=memory)
        parsed = interpret.external(text, turn=turn, context=context, lang=lang)
        advice = parsed.pop("_advice", "")
        if parsed or advice:
            notice = tr("Помогает ", "Assisted by ") + interpret.provider_name()
            state["recent_turns"] = (memory + [[text[:180], advice[:120]]])[-2:]
        elif turn.status == "filtered":
            notice = tr("Использую проверенные данные калькулятора", "Using calculator data")
        elif turn.status in ("visitor_limit", "budget_limit"):
            notice = tr(
                "Лимит ИИ исчерпан. Продолжаю локально.", "AI limit reached. Continuing locally."
            )
        else:
            notice = tr("Локальный расчёт · ИИ недоступен", "Local calculation · AI unavailable")
        if parsed.get("bits") not in ("4", "8", "16"):
            parsed.pop("bits", None)
        if state.get("task") and parsed.get("task") in ("cheap", "cost"):
            parsed.pop("task")
        values = {**parsed, **values}
    for provider in live(Provider):
        if provider.name.lower() in t or provider.slug == t:
            action(provider.name, "/providers/" + provider.slug)
            guide = live(Article).filter(slug=provider.slug + "-start", deal__isnull=True).first()
            if guide:
                action(tr(guide.name, guide.title_en), "/guides/" + guide.slug)
            state["provider"] = provider.slug
            if not re.search(r"цен|стоим|cheap|cost|price|gpu|гб|gb|аренд|rent", t):
                return answer(
                    tr(provider.ru, provider.en)
                    + "\n"
                    + tr(
                        "Откройте карточку провайдера для перехода на его сайт. Для подбора укажите GPU или объём памяти.",
                        "Use the provider profile to visit its site. Specify a GPU or memory requirement to search.",
                    ),
                    field,
                )
    if re.search("как начать|инструкц|зарегистрир|how to start|sign up|getting started", t):
        slug = "comfyui" if "comfy" in t else "start"
        guide = live(Article).filter(slug=slug, deal__isnull=True).first()
        if guide:
            action(tr(guide.name, guide.title_en), "/guides/" + guide.slug)
            return answer(tr(guide.ru, guide.en), field)
    if not advice and re.search(r"что такое|объясни|what is|explain|что значит", t):
        action(tr("Как оценить память", "Estimating memory"), "/guides/memory")
        if re.search("spot|спот", t):
            action(tr("Подробнее о Spot", "More on spot"), "/guides/spot")
            return answer(
                tr(
                    "Spot можно прервать. Для долгой задачи сохраняйте прогресс на отдельный диск. Для чата удобнее аренда по запросу.",
                    "Spot can be interrupted. Save checkpoints to separate storage. On-demand is easier for chat.",
                ),
                field,
            )
        return answer(
            tr(
                "GPU выполняет вычисления. VRAM — его память. В ней размещаются веса модели, кеш и промежуточные данные. Напишите название модели или задачу.",
                "A GPU runs computations. VRAM holds weights, cache and intermediate data. Tell me your model or task.",
            ),
            field,
        )
    if re.search(r"(?<!\w)-\s*\d", t):
        raise ValueError
    if field and re.fullmatch(r"\d+(?:[.,]\d+)?", t):
        values[field] = t.replace(",", ".")
    if (
        field == "rate"
        and "budget" in values
        and "rate" not in values
        and not re.search(r"бюджет|до |budget|under|месяц|month", t)
    ):
        values["rate"] = values.pop("budget")
    if (
        state.get("task")
        and values.get("task") == "cost"
        and (field or "rate" in values or "hours" in values)
    ):
        values.pop("task")
    if field == "hours" and "hours" in values and not values.get("total_hours"):
        values["daily"] = True
    if (
        "params" in values
        and values.get("task") in (None, "cost")
        and state.get("task") not in ("train", "tune")
    ):
        values["task"] = "llm"
    for model in live(AIModel).filter(task="llm"):
        if (
            model.name.lower() in t
            or model.slug == t
            or (model.name.lower().split("-")[0].split(".")[0] in t and "params" not in values)
        ):
            if values.get("task") not in ("train", "tune") and state.get("task") not in (
                "train",
                "tune",
            ):
                values.update(task="llm", model=model.slug)
            values["params"] = str(model.params)
            break
    hardware = re.sub(r"\brtx\s*(?=\d)", "rtx ", t)
    for gpu in sorted(live(GPU), key=lambda gpu: -len(gpu.name)):
        if re.search(r"\b" + re.escape(gpu.name.lower().removeprefix("rtx ")) + r"\b", hardware):
            values["gpu"] = gpu.slug
            values.setdefault("task", "cost")
            break
    else:
        if re.search(r"\brtx\s*\d{4}", t):
            return answer(
                tr(
                    "Этой модели пока нет в справочнике. Укажите объём VRAM или выберите карту.",
                    "This model is not in the catalogue. Enter a VRAM requirement or choose a card.",
                ),
                choices=["RTX 4090", "RTX 5090", "24 GB"],
            )
    if field == "bits" and re.search("не знаю|not sure|unsure", t):
        values["bits"] = "4"
    if field == "params" and re.search("не знаю|not sure|unsure", t):
        action(tr("Каталог моделей", "Model catalog"), "/models")
        return answer(
            tr(
                "Для пробы выберите размер модели. 7B означает примерно 7 миллиардов параметров. Более крупные модели обычно требуют больше памяти.",
                "Choose a size to explore. 7B means about 7 billion parameters. Larger models usually require more memory.",
            ),
            "params",
            ["7B", "8B", "32B"],
        )
    if "hours" in values:
        state.pop("total_hours", None)
    if "currency" in values and values["currency"] != state["currency"]:
        state.pop("rate", None)
        state.pop("budget", None)
    if "params" in values and "model" not in values:
        state.pop("model", None)
    if values.get("task") and state.get("task") and values["task"] != state["task"]:
        for key in ("gpu", "model", "params", "vram", "rate", "count", "unit"):
            state.pop(key, None)
    state.update(values)
    mode = state.get("task")
    money = state["currency"]
    requested = None
    if state.get("gpu"):
        requested = live(GPU).filter(slug=state["gpu"]).first()
        if requested:
            action(str(requested), "/gpu/" + requested.slug)
    if not mode and (state.get("vram") or state.get("provider") or state.get("budget")):
        mode = state["task"] = "cheap"
    if not mode:
        action(tr("Поиск по каталогу", "Search catalog"), "/offers?" + urlencode({"q": text[:120]}))
        return answer(
            tr(
                "Что хотите сделать? Могу подобрать карту для модели, найти недорогую аренду или рассчитать расходы по вашей ставке.",
                "What are you trying to do? I can size a model, find low-cost GPUs or calculate rental costs.",
            ),
            "",
            [
                "LLM",
                tr("Генерация видео", "Video"),
                tr("Самый дешёвый GPU", "Cheapest GPU"),
                tr("Стоимость аренды", "Rental cost"),
            ],
        )
    details = []
    minimum = 0
    if mode in ("llm", "train", "tune"):
        if not state.get("params"):
            return answer(
                tr(
                    "Какая модель или сколько в ней миллиардов параметров? Для MoE укажите общий размер. Можно взять пример для расчёта.",
                    "Which model or how many billion parameters? For MoE use all parameters. You can pick an example.",
                ),
                "params",
                ["7B", "8B", "32B", "70B"],
            )
        if mode == "llm" and not state.get("bits"):
            return answer(
                tr(
                    "В каком формате будут веса? 4 бита экономят память. Для первого расчёта можно выбрать этот вариант.",
                    "What weight format? 4-bit uses less memory and is a good first estimate.",
                ),
                "bits",
                ["4 bit", "8 bit", "16 bit"],
            )
        estimate = advisor(state)
        minimum = estimate["recommended"]
        if mode == "llm":
            ctx = state.get("context", "4096")
            model_name = state.get("model") or state["params"] + "B"
            details.append(
                tr(
                    f"{model_name} · {state['bits']} бит · контекст {ctx} · 1 запрос. Веса ≈ {estimate['weights']} GB, с кешем и запасом 15% рекомендую от {minimum} GB VRAM.",
                    f"{model_name} · {state['bits']} bit · context {ctx} · 1 request. Weights ≈ {estimate['weights']} GB. Allow {minimum} GB VRAM including cache and 15% margin.",
                )
            )
        else:
            details.append(
                tr(
                    f"Грубая оценка на одну карту — от {minimum} GB с запасом. Расход на активации зависит от настроек.",
                    f"Allow around {minimum} GB on one GPU. Activation memory depends on settings.",
                )
            )
        if mode == "llm" and not estimate["known"]:
            details.append(
                tr(
                    "Архитектура не указана. Использую верхнюю границу оценки кеша.",
                    "Architecture unspecified. Using the upper cache estimate.",
                )
            )
        action(
            tr("Изменить параметры", "Edit settings"),
            "/tools/gpu-advisor?"
            + urlencode(
                {k: v for k, v in state.items() if k in ("task", "model", "params", "bits", "context")}
            )
            + "&run=1",
        )
    elif mode in ("image", "video", "render") and not state.get("vram"):
        action(tr("Подробный расчёт", "Detailed estimate"), "/tools/gpu-advisor?task=" + mode)
        if mode != "render":
            action(tr("Как начать с ComfyUI", "ComfyUI guide"), "/guides/comfyui")
        if re.search("не знаю|unsure|not sure", t):
            return answer(
                tr(
                    "Выберите пробный фильтр по памяти. Это не гарантия запуска. Начните с одного кадра или изображения и проверьте пик VRAM в своём процессе.",
                    "Select an exploratory memory filter. Start with one image or frame and measure peak VRAM. Fit is not guaranteed.",
                ),
                "vram",
                ["12 GB", "24 GB", "48 GB"],
            )
        return answer(
            tr(
                "Сколько видеопамяти требуется вашему проекту? Для графики это зависит от разрешения, размера пакета и настроек. Укажите пик VRAM или выберите «Не знаю».",
                "How much memory does your project need? Resolution, batch size and settings matter. Enter peak VRAM or select “Not sure”.",
            ),
            "vram",
            ["12 GB", "24 GB", "48 GB", tr("Не знаю", "Not sure")],
        )
    if state.get("vram"):
        minimum = max(minimum, num(state, "vram", lo=1, integer=True))
    if minimum and not state.get("gpu"):
        card = live(GPU).filter(vram__gte=minimum).order_by("vram", "id").first()
        if card:
            details.append(
                tr(
                    f"По памяти подходит {card.name} ({card.vram} GB). Проверьте совместимость движка.",
                    f"{card.name} ({card.vram} GB) meets the memory filter. Check runtime compatibility.",
                )
            )
            action(card.name, "/gpu/" + card.slug)
        else:
            details.append(
                tr(
                    "В каталоге нет одной карты с такой памятью. Проверьте шардирование.",
                    "No single card in the catalog has enough memory. Check sharding support.",
                )
            )
    if mode == "cost" and not any(state.get(k) for k in ("rate", "gpu", "vram", "provider")):
        return answer(
            tr(
                f"Какова ставка за один GPU в час в {money}? Можно указать другую валюту или название карты.",
                f"What is the hourly GPU rate in {money}? You can specify another currency or a GPU name.",
            ),
            "rate",
        )
    if not state.get("hours") and (state.get("budget") or state.get("rate")):
        return answer(
            "\n".join(
                details
                + [
                    tr(
                        "Сколько часов в день планируете работать? Возьму 30 дней, если не укажете другой срок.",
                        "How many hours per day? I’ll assume 30 days unless you specify another period.",
                    )
                ]
            ),
            "hours",
            [tr("1 час в день", "1 hour per day"), tr("4 часа в день", "4 hours per day"), "24/7"],
        )
    hours = num(state, "hours", 1, 0.001, 744 if state.get("total_hours") else 24)
    days = num(
        state,
        "days",
        30 if state.get("daily") and not state.get("total_hours") else 1,
        1,
        3650,
        True,
    )
    period = hours * days
    budget = num(state, "budget") if state.get("budget") else None
    if state.get("rate"):
        if state.get("total_hours"):
            rental(dict(state, days=1, hours=1))
            count = num(state, "count", 1, 1, 1024, True) if state.get("unit") != "instance-hour" else 1
            total = num(state, "rate") * hours * count
            details.append(
                tr(
                    f"За {hours} ч в месяц — {total:.2f} {money} без доплат.",
                    f"{hours} h monthly costs {total:.2f} {money} before extras.",
                )
            )
            action(tr("Калькулятор аренды", "Rental calculator"), "/tools/rental-calculator")
            return answer("\n".join(details))
        state["days"] = str(days)
        bill = rental(dict(state, days=days))
        details.append(
            tr(
                f"За {days} дн. по {hours} ч — {bill['total']} {money}. За 7 дней — {bill['week']} {money}. Диск, трафик и налоги не включены.",
                f"{days} days × {hours} h costs {bill['total']} {money}. 7 days: {bill['week']} {money}. Storage, traffic and taxes excluded.",
            )
        )
        action(
            tr("Все расходы", "Full breakdown"),
            "/tools/rental-calculator?"
            + urlencode(
                {
                    k: v
                    for k, v in state.items()
                    if k in ("rate", "days", "hours", "count", "unit", "currency")
                }
            ),
        )
        return answer("\n".join(details))
    args = dict(
        vram=minimum, count=state.get("count", 1), available="yes", kind=state.get("kind", "on-demand")
    )
    if state.get("provider"):
        args["provider"] = state["provider"]
    if state.get("gpu"):
        args["gpu"] = state["gpu"]
    if budget is not None:
        details.append(
            tr(
                f"Бюджет {budget} {money} на {days} дн. × {hours} ч — около {budget / period:.3f} {money}/ч до доплат.",
                f"Budget {budget} {money} over {days} days × {hours} h allows about {budget / period:.3f} {money}/h before extras.",
            )
        )
        args["max"] = format(budget / period, ".10f")
    if (
        settings.VAST_LIVE
        and args["kind"] == "on-demand"
        and args.get("provider", "vastai") == "vastai"
    ):
        provider = live(Provider).select_related("affiliate").filter(slug="vastai").first()
        if provider and (not args.get("gpu") or requested):
            if money != "USD" and budget is not None:
                details.append(
                    tr(
                        "Vast.ai указывает ставки в USD. Для проверки бюджета укажите его в USD.",
                        "Vast.ai quotes in USD. Specify a USD budget to check that limit.",
                    )
                )
            else:
                try:
                    checked_at, market = vast.search(
                        requested, int(minimum), int(num(args, "count", 1, 1, 1024, True))
                    )
                    quotes = vast.select(market, period, budget)
                except vast.Unavailable:
                    details.append(
                        tr(
                            "Vast.ai временно не отвечает. Проверю сохранённые тарифы.",
                            "Vast.ai search unavailable. Checking saved rates.",
                        )
                    )
                else:
                    if quotes:
                        stamp = datetime.fromtimestamp(checked_at, timezone.utc).strftime(
                            "%d.%m %H:%M:%S UTC"
                        )
                        details.append(
                            tr(
                                f"Vast.ai · по запросу · расчёт за {period} ч в USD. Проверено {stamp}.",
                                f"Vast.ai · on-demand · {period} h estimate in USD. Checked {stamp}.",
                            )
                        )
                        details.append(
                            tr(
                                "Ставка за весь инстанс. Подбор по памяти и цене, надёжность от 98%. На площадке сверьте Machine ID, доступность и доплаты за диск и трафик.",
                                "Full instance rate. Matched by memory and price, reliability ≥98%. Check Machine ID, stock and extra storage and network fees on the marketplace.",
                            )
                        )
                        url, partner = target(provider)
                        if url:
                            links.append(
                                dict(
                                    label=tr("Открыть Vast.ai ↗", "Open Vast.ai ↗"),
                                    url=f"/go/vastai?from={base}/chat",
                                    partner=partner,
                                )
                            )
                        return answer(
                            "\n".join(details), choices=[tr("Обновить цены", "Refresh prices")]
                        )
                    details.append(
                        tr(
                            "На Vast.ai нет подходящих предложений среди проверенных машин с надёжностью от 98%.",
                            "No matching verified Vast.ai listings with at least 98% reliability.",
                        )
                    )
    rows = [
        x
        for x in filters(args, money)
        if x.comparable and (budget is None or x.cost * period <= budget)
    ]
    if not rows:
        details.append(
            tr(
                "Проверенных тарифов по этим условиям пока нет. Можете прислать ставку за час для расчёта.",
                "No verified matching offers yet. Enter an hourly rate for a manual estimate.",
            )
        )
    else:
        details.append(
            tr(
                f"За {period} ч без доплат, {args['kind']}:",
                f"For {period} h before extras, {args['kind']}:",
            )
        )
        # Distinct verified offers only. Memory is not a performance benchmark.
        cheapest = min(rows, key=lambda x: x.cost)
        best = min(rows, key=lambda x: x.cost / max(1, x.gpu.vram))
        largest = max(rows, key=lambda x: (x.gpu.vram, -x.cost))
        selected = []
        for x, tier in [
            (cheapest, tr("Минимум затрат", "Lowest cost")),
            (best, tr("Цена за ГБ", "Cost per GB")),
            (largest, tr("Запас памяти", "Most VRAM")),
        ]:
            if x in selected:
                continue
            selected.append(x)
            links.append(
                dict(
                    label=f"{tier} · {x.provider.name} · {x.count} × {x.gpu.name} · {x.cost * period:.2f} {money} ↗",
                    url=f"/go/{x.provider.slug}?offer={x.pk}&from={base}/chat",
                    partner=x.partner,
                )
            )
    if rows and len(selected) > 1:
        action(
            tr("Сравнить варианты", "Compare options"),
            "/compare?ids=" + ",".join(str(x.pk) for x in selected) + "&cur=" + money,
        )
    action(tr("Цены на аренду", "Rental prices"), "/offers?" + urlencode(args) + "&cur=" + money)
    action(tr("Калькулятор аренды", "Rental calculator"), "/tools/rental-calculator")
    return answer("\n".join(details), "rate" if not rows else "")


@require_POST
def chat(request):
    try:
        if len(request.body) > 6000:
            raise ValueError
        data = json.loads(request.body)
        if not isinstance(data, dict) or not isinstance(data.get("state", ""), str):
            raise ValueError
        return JsonResponse(reply(data, meter.visitor(request)))
    except (
        ValueError,
        TypeError,
        AttributeError,
        ArithmeticError,
        signing.BadSignature,
        RecursionError,
    ):
        return JsonResponse({"error": "invalid_input"}, status=400)
