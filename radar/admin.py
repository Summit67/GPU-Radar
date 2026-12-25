import csv

from django.conf import settings
from django.contrib import admin, messages
from django.contrib.admin.models import LogEntry
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Count, Sum
from django.http import HttpResponseForbidden
from django.shortcuts import redirect, render
from django.utils import timezone
from django.utils.html import format_html_join

from radar import models as m
from radar.integrations import partners
from radar.integrations.reviews import propose
from radar.integrations.services import FIELDS, parse, sync
from radar.integrations.sources import LABELS, SOURCES

admin.site.site_header = "GPU Radar"
admin.site.site_title = "Панель управления GPU Radar"
admin.site.index_title = "Обзор"
admin.site.site_url = "/ru"

admin.site.index_template = "dashboard.html"


class Pages(admin.ModelAdmin):
    list_display = ["name", "slug", "status", "checked"]
    list_filter = ["status"]
    search_fields = ["name", "slug"]
    prepopulated_fields = {"slug": ("name",)}


class QueueForReview(Exception):
    pass


class ReviewAdmin(admin.ModelAdmin):
    def has_delete_permission(self, request, obj=None):
        return not settings.TELEGRAM_REVIEW and super().has_delete_permission(request, obj)

    def save_model(self, request, obj, form, change):
        if settings.TELEGRAM_REVIEW and (
            obj.status == "published"
            or (change and self.model.objects.filter(pk=obj.pk, status="published").exists())
        ):
            raise QueueForReview(obj)
        super().save_model(request, obj, form, change)

    def changeform_view(self, request, object_id=None, form_url="", extra_context=None):
        if settings.TELEGRAM_REVIEW and request.method == "GET":
            self.message_user(
                request,
                "Изменения опубликованных записей и новые публикации отправляются на согласование в Telegram. Для акций укажите источник и отметьте «Проверено».",
                level=messages.INFO,
            )
        try:
            return super().changeform_view(request, object_id, form_url, extra_context)
        except QueueForReview as pending:
            try:
                row = propose(pending.args[0], "Админка")
                self.message_user(
                    request,
                    f"Заявка №{row.pk} ожидает подтверждения в Telegram." if row else "Изменений нет.",
                )
                return redirect("admin:radar_" + self.model._meta.model_name + "_changelist")
            except ValidationError as error:
                self.message_user(request, " ".join(error.messages), level=messages.ERROR)
                return redirect(request.path)


@admin.register(m.Deal)
class Deals(ReviewAdmin, Pages):
    pass


@admin.register(m.Article)
class Guides(Pages):
    def get_queryset(self, request):
        return super().get_queryset(request).filter(deal__isnull=True)


for model in (m.Provider, m.GPU, m.AIModel):
    admin.site.register(model, Pages)


@admin.register(m.Offer)
class Offers(ReviewAdmin):
    list_display = [
        "external_id",
        "provider",
        "gpu",
        "price",
        "currency",
        "unit",
        "available",
        "until",
        "status",
    ]
    list_filter = ["status", "provider", "available"]
    search_fields = ["external_id", "gpu__name"]


@admin.register(m.Integration)
class Integrations(admin.ModelAdmin):
    list_display = ["provider", "references", "mode", "confirmed", "interval_minutes"]
    list_select_related = ("provider",)
    readonly_fields = ("references", "limitations")

    @admin.display(description="Где проверять")
    def references(self, obj):
        if not obj or not obj.provider_id:
            return "Выберите провайдера"
        row = SOURCES.get(obj.provider.name, {})
        return (
            format_html_join(
                " · ",
                '<a href="{}" target="_blank" rel="noopener noreferrer">{}</a>',
                ((row[k], label) for k, label in LABELS.items() if row.get(k)),
            )
            or "Нет данных"
        )

    @admin.display(description="Как сверять")
    def limitations(self, obj):
        return SOURCES.get(obj.provider.name, {}).get("note", "") if obj and obj.provider_id else ""

    list_filter = ["mode", "confirmed"]
    fieldsets = [
        (
            "Получение цен",
            {
                "fields": (
                    "provider",
                    "references",
                    "limitations",
                    "mode",
                    "documentation",
                    "interval_minutes",
                ),
                "description": "Для реферальных ссылок откройте раздел «Партнёрские программы». Автообновление требует адаптера провайдера.",
            },
        ),
        ("Права и ограничения", {"fields": ("permissions", "confirmed")}),
    ]
    actions = ["run"]

    @admin.action(description="Запустить синхронизацию", permissions=["change"])
    def run(self, r, queryset):
        for item in queryset:
            self.message_user(r, str(item) + " — " + partners.result_label(sync(item).result))


@admin.register(m.Conversion)
class Revenue(admin.ModelAdmin):
    list_display = ["reference", "provider", "amount", "currency", "state", "time", "channel"]
    list_filter = ["state", "currency", "provider"]
    search_fields = ["reference", "provider__name", "report"]
    ordering = ["-time"]


@admin.register(m.Rate)
class Rates(admin.ModelAdmin):
    list_display = ["currency", "per_usd", "date"]


for other in [m.Info]:
    admin.site.register(other)


@admin.register(m.Config)
class SettingsAdmin(admin.ModelAdmin):
    exclude = ("ai_chat",)

    def has_add_permission(self, r):
        return not m.Config.objects.exists() and super().has_add_permission(r)

    def has_delete_permission(self, r, obj=None):
        return False


class ReadOnly(admin.ModelAdmin):
    def get_search_fields(self, request):
        if self.model is m.Click:
            return ["path", "provider__name", "channel", "campaign"]
        return super().get_search_fields(request)

    def get_list_filter(self, request):
        if self.model is m.Click:
            return ["affiliate", "provider", "time"]
        return super().get_list_filter(request)

    def has_change_permission(self, *args):
        return False

    def has_add_permission(self, *args):
        return False

    def has_delete_permission(self, *args):
        return False

    @admin.display(description="Результат")
    def result_label(self, obj):
        return partners.result_label(obj.result)

    def get_list_display(self, r):
        if self.model is m.SyncRun:
            return ["time", "provider", "result_label"]
        return [f.name for f in self.model._meta.fields]


for event in (m.Click, m.SyncRun, LogEntry):
    admin.site.register(event, ReadOnly)


@admin.register(m.Review)
class ReviewLog(ReadOnly):
    list_filter = ["state", "kind", "provider"]
    search_fields = ["key", "provider__name"]

    def get_list_display(self, r):
        return [
            "id",
            "time",
            "provider",
            "key",
            "kind",
            "origin",
            "state",
            "deadline",
            "notified",
            "decided",
        ]


@admin.register(m.PriceHistory)
class History(ReadOnly):
    list_filter = ["provider", "currency", "unit"]
    search_fields = ["code", "gpu", "provider__name"]

    def get_list_display(self, r):
        return ["time", "provider", "code", "gpu", "region", "previous", "current", "currency", "unit"]


admin.site.register(m.DailyReport, ReadOnly)


def dashboard(r):
    if not r.user.has_perm("radar.view_offer"):
        return HttpResponseForbidden()
    rows = []
    raw = ""
    if r.method == "POST":
        if not all(r.user.has_perm("radar." + op + "_offer") for op in ("add", "change")):
            return HttpResponseForbidden()
        try:
            f = r.FILES.get("file")
            raw = f.read(1000001).decode("utf-8-sig") if f else r.POST.get("raw", "")
            if f and f.size > 1000000:
                raise ValueError("CSV > 1 MB")
            with transaction.atomic():
                rows = parse(raw)
                if not f and r.POST.get("confirm"):
                    editor = admin.site._registry[m.Offer]
                    for row in rows:
                        if settings.TELEGRAM_REVIEW:
                            propose(row, "CSV")
                            continue
                        new = row.pk is None
                        row.save()
                        (editor.log_addition if new else editor.log_change)(r, row, "CSV")
                    messages.success(
                        r,
                        "Изменения направлены в Telegram на согласование."
                        if settings.TELEGRAM_REVIEW
                        else f"Записей сохранено — {len(rows)}",
                    )
                    return redirect(r.path)
        except (ValidationError, ValueError, UnicodeError, csv.Error) as ex:
            m.SyncRun.objects.create(result="CSV error")
            messages.error(r, str(ex))
    offers = m.Offer.objects.filter(
        status="published", provider__status="published", gpu__status="published"
    )
    ctx = dict(
        admin.site.each_context(r),
        title="Отчёт и импорт",
        fresh=offers.filter(until__gt=timezone.now()).count(),
        old=offers.filter(until__lte=timezone.now()).count(),
        errors=m.SyncRun.objects.filter(result="CSV error").count(),
        raw=raw,
        rows=rows,
        review=settings.TELEGRAM_REVIEW,
        header=",".join(FIELDS),
    )
    if r.user.is_superuser:
        ctx["clicks"] = (
            m.Click.objects.values(
                "provider__name", "path", "channel", "campaign", "time__date", "affiliate"
            )
            .annotate(n=Count("pk"))
            .order_by("-time__date")[:500]
        )
        ctx["sales"] = (
            m.Conversion.objects.filter(state="approved")
            .values("provider__name", "currency", "channel", "time__date")
            .annotate(n=Count("pk"), total=Sum("amount"))
        )
    return render(r, "report.html", ctx)


def assistant_stats(request):
    from collections import Counter
    from decimal import Decimal

    from radar.assistant import interpret, meter

    if not request.user.is_superuser:
        return HttpResponseForbidden()
    config = m.Config.objects.first()
    if request.method == "POST":
        if not config or request.POST.get("action") != "save_chat":
            return HttpResponseForbidden()
        config.ai_chat = request.POST.get("ai_chat") == "on"
        config.save(update_fields=["ai_chat"])
        admin.site._registry[m.Config].log_change(request, config, "Изменён режим ИИ-консультанта")
        messages.success(request, "Настройки консультанта сохранены.")
        return redirect(request.path)
    today = timezone.now().replace(hour=0, minute=0, second=0, microsecond=0)
    month = today.replace(day=1)
    turns = m.ChatTurn.objects.filter(time__gte=month)
    clicks = m.Click.objects.filter(time__gte=month, path__in=["/ru/chat", "/en/chat"])

    def money(value):
        return Decimal(value) / 1000000

    def top(key):
        return list(
            turns.exclude(**{key: ""}).values(key).annotate(n=Count("id")).order_by("-n", key)[:10]
        )

    labels = dict(
        llm="Языковые модели",
        image="Изображения",
        video="Видео",
        render="3D",
        train="Обучение",
        tune="Дообучение",
        cost="Расчёт цены",
        cheap="Поиск по бюджету",
    )
    tasks = [(labels.get(row["task"], row["task"]), row["n"]) for row in top("task")]
    names = dict(m.GPU.objects.values_list("slug", "name"))
    cards = [(names.get(row["gpu"], row["gpu"]), row["n"]) for row in top("gpu")]
    counts = Counter(
        slug
        for group in turns.exclude(providers=[]).values_list("providers", flat=True).iterator()
        for slug in set(group)
    )
    providers = [(p.name, counts[p.slug]) for p in m.Provider.objects.filter(slug__in=counts)]
    providers.sort(key=lambda pair: -pair[1])
    used = meter.total(turns)
    daily = meter.total(turns.filter(time__gte=today))
    metrics = [
        ("Посетители по IP", turns.values("visitor").distinct().count()),
        ("Диалоги", turns.values("dialog").distinct().count()),
        ("Сообщения", turns.count()),
        ("Ответы ИИ", turns.filter(status="ai").count()),
        ("Токены", turns.aggregate(t=Sum("tokens"))["t"] or 0),
        ("Локально из-за лимита", turns.filter(status__in=["budget_limit", "visitor_limit"]).count()),
        ("Ошибки API", turns.filter(status__in=["error", "unknown_rate"]).count()),
        ("Переходы из чата", clicks.count()),
        ("Из них партнёрские", clicks.filter(affiliate=True).count()),
    ]
    return render(
        request,
        "assistant_stats.html",
        dict(
            admin.site.each_context(request),
            title="Радар · ИИ-консультант",
            active=interpret.enabled(),
            config=config,
            ready=interpret.configured(),
            provider=interpret.provider_name(),
            daily=money(daily),
            day_max=money(meter.DAY),
            monthly=money(used),
            month_max=money(meter.MONTH),
            estimate=money(meter.total(turns.filter(tokens__gt=0))),
            held=money(meter.total(turns.filter(tokens=0))),
            metrics=metrics,
            groups=[
                ("Задачи", tasks),
                ("GPU в подборе", cards),
                ("Рекомендации провайдеров", providers),
            ],
            month=month,
            limit=meter.PER_VISITOR,
        ),
    )
