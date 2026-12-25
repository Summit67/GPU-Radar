"""Панель управления партнёрскими ссылками."""

from collections import defaultdict

from django import forms
from django.contrib import admin
from django.db.models import Count, Sum
from django.utils import timezone
from django.utils.html import format_html

from radar import models as m
from radar.catalog import target
from radar.integrations import progress

STATES = {
    "live": "Подключена",
    "empty": "Нет ссылки",
    "draft": "Не включена",
    "expired": "Истёк срок",
    "hidden": "Провайдер скрыт",
    "check": "Нужна проверка",
}


def result_label(result):
    return {
        "ok": "Успешно",
        "disabled / manual": "Ручной режим или нет подключения",
        "CSV error": "Ошибка импорта таблицы",
    }.get(result, "Ошибка · " + result)


def status(a):
    if not a.target:
        return "empty"
    if a.expires and a.expires <= timezone.now():
        return "expired"
    if not a.approved:
        return "draft"
    if a.provider.status != "published":
        return "hidden"
    return "live" if target(a.provider)[1] else "check"


def counts():
    totals = dict.fromkeys(STATES, 0)
    for item in m.Affiliate.objects.select_related("provider"):
        totals[status(item)] += 1
    totals["missing"] = m.Provider.objects.filter(affiliate__isnull=True).count()
    totals["total"] = sum(totals.values())
    return totals


def month_start():
    return timezone.now().replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def earnings(qs, *groups):
    return (
        qs.filter(state="approved", time__gte=month_start())
        .values(*groups, "currency")
        .annotate(value=Sum("amount"))
        .order_by("currency")
    )


def amount(value, currency):
    return f"{value.normalize():f} {currency}".replace(".", ",")


class StateFilter(admin.SimpleListFilter):
    title = "Состояние ссылки"
    parameter_name = "connection"

    def lookups(self, request, model_admin):
        return list(STATES.items())

    def queryset(self, request, queryset):
        if self.value() in STATES:
            return queryset.filter(pk__in=[a.pk for a in queryset if status(a) == self.value()])


class PartnerForm(forms.ModelForm):
    progress_version = forms.CharField(required=False, widget=forms.HiddenInput)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        stamp = self.instance.progress_at
        self.initial["progress_version"] = stamp.isoformat() if stamp else ""

    class Meta:
        model = m.Affiliate
        fields = "__all__"
        widgets = {
            "conditions": forms.Textarea(attrs={"rows": 3}),
            "target": forms.URLInput(attrs={"placeholder": "https://", "autocomplete": "off"}),
        }
        help_texts = {
            "target": "Скопируйте персональную ссылку из кабинета партнёра целиком, вместе с кодом приглашения.",
            "program": "Официальная страница с условиями или регистрацией. Посетителей сюда не перенаправляем.",
            "proof": "Ссылка на условия или подтверждение участия без ключей и паролей. Видна только в панели управления.",
            "checked": "Дата, когда вы проверили ссылку и условия программы.",
            "expires": "Оставьте пустым для бессрочной ссылки. Время по UTC.",
            "approved": "Подтверждаю участие и проверку ссылки. При включении система подставит страницу программы и дату проверки, если они не заполнены.",
            "promo": "Для вашего учёта. Не добавляется к ссылке автоматически.",
        }

    def clean(self):
        data = super().clean()
        if self.instance.pk and data.get("progress_version", "") != self.initial["progress_version"]:
            raise forms.ValidationError(
                "Счётчик клиентов изменился. Обновите страницу перед сохранением."
            )
        p, url = data.get("provider") or getattr(self.instance, "provider", None), data.get("target")
        if url and url in (data.get("program"), data.get("signup")):
            self.add_error(
                "target", "Это общая страница. Вставьте персональную ссылку из кабинета партнёра."
            )
        elif url and p and not m.referral_domain(p, url):
            self.add_error(
                "target",
                "Домен отличается от сайта провайдера. Проверьте адрес и список разрешённых доменов.",
            )
        if data.get("approved"):
            if data.get("program") and data.get("target"):
                if not data.get("proof"):
                    data["proof"] = data["program"]
                if (
                    not data.get("checked")
                    or self.instance.target != data["target"]
                    or not self.instance.approved
                ):
                    data["checked"] = timezone.localdate()
            if data.get("expires") and data["expires"] <= timezone.now():
                self.add_error("expires", "Срок уже истёк. Обновите дату или отключите ссылку.")
        return data


def join_label(obj):
    return {
        "massed-compute": "Подать заявку",
        "runpod": "Кабинет",
        "vastai": "Кабинет",
        "selectel": "Кабинет",
        "timeweb-cloud": "Агентам",
        "thunder-compute": "Бонусы",
    }.get(obj.provider.slug, "Регистрация")


@admin.register(m.Affiliate)
class Partners(admin.ModelAdmin):
    form = PartnerForm
    list_display = [
        "provider",
        "connection",
        "progress_meter",
        "terms_short",
        "traffic",
        "income",
        "program_link",
    ]
    search_fields = ["provider__name", "provider__slug", "promo"]
    search_help_text = "Поиск по провайдеру или промокоду"
    list_filter = [StateFilter, "payout", "cash_active"]
    ordering = ["provider__name"]
    actions = None
    change_list_template = "admin/partners.html"
    change_form_template = "admin/partner_form.html"
    fieldsets = [
        ("Ваша ссылка", {"fields": ("provider", "target", "approved")}),
        (
            "Переход на денежные выплаты",
            {
                "fields": (
                    "progress_meter",
                    "qualified",
                    "customer_goal",
                    "qualification",
                    "cash_active",
                    "progress_at",
                    "reminded_at",
                    "progress_version",
                ),
                "description": "Внесите данные из отчёта партнёра. При достижении цели бот напомнит о переходе в Telegram. Денежный статус подтверждает сам партнёр.",
            },
        ),
        (
            "Дополнительно",
            {"classes": ("collapse",), "fields": ("promo", "proof", "checked", "expires")},
        ),
        (
            "Изменить условия программы",
            {
                "classes": ("collapse",),
                "fields": (
                    "program",
                    "signup",
                    "payout",
                    "commission",
                    "minimum_payout",
                    "methods",
                    "duration",
                    "conditions",
                    "reviewed",
                ),
            },
        ),
    ]

    def get_readonly_fields(self, request, obj=None):
        return (("provider",) if obj else ()) + ("progress_meter", "progress_at", "reminded_at")

    @admin.display(description="Прогресс по клиентам")
    def progress_meter(self, obj):
        if not obj.customer_goal or obj.qualified is None:
            return progress.summary(obj)
        return format_html(
            '<div class="partner-meter"><strong>{} / {}</strong><progress max="{}" value="{}"></progress><span>{}</span></div>',
            obj.qualified,
            obj.customer_goal,
            obj.customer_goal,
            min(obj.qualified, obj.customer_goal),
            progress.summary(obj),
        )

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name == "provider":
            kwargs["queryset"] = m.Provider.objects.filter(affiliate__isnull=True).order_by("name")
        return super().formfield_for_foreignkey(db_field, request, **kwargs)

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("provider")

    def get_list_display(self, request):
        hide = set()
        if not request.user.has_perm("radar.view_click"):
            hide.add("traffic")
        if not request.user.has_perm("radar.view_conversion"):
            hide.add("income")
        return [f for f in self.list_display if f not in hide]

    @admin.display(description="Состояние")
    def connection(self, obj):
        key = status(obj)
        return format_html('<span class="status {}">{}</span>', key, STATES[key])

    @admin.display(description="Переходы")
    def traffic(self, obj):
        return obj.hits

    @admin.display(description="Доход")
    def income(self, obj):
        return obj.revenue or "—"

    @admin.display(description="Комиссия и выплаты")
    def terms_short(self, obj):
        return format_html(
            '<strong>{}</strong><br><span class="reward">{}</span>',
            obj.commission or "Не подтверждено",
            obj.get_payout_display(),
        )

    @admin.display(description="Участие")
    def program_link(self, obj):
        if obj.signup:
            return format_html(
                '<a target="_blank" rel="noopener noreferrer" href="{}">{} ↗</a>',
                obj.signup,
                join_label(obj),
            )
        return "Нет данных"

    def changelist_view(self, request, extra_context=None):
        missing = m.Provider.objects.filter(affiliate__isnull=True).order_by("name")
        response = super().changelist_view(
            request, dict(extra_context or {}, missing=missing, totals=counts())
        )
        cl = getattr(response, "context_data", {}).get("cl")
        if cl:
            ids = [a.provider_id for a in cl.result_list]
            clicks = {}
            income = defaultdict(list)
            if "traffic" in cl.list_display:
                clicks = dict(
                    m.Click.objects.filter(provider_id__in=ids, time__gte=month_start(), affiliate=True)
                    .values_list("provider_id")
                    .annotate(n=Count("pk"))
                )
            if "income" in cl.list_display:
                for row in earnings(m.Conversion.objects.filter(provider_id__in=ids), "provider_id"):
                    income[row["provider_id"]].append(amount(row["value"], row["currency"]))
            for item in cl.result_list:
                item.hits = clicks.get(item.provider_id, 0)
                item.revenue = " · ".join(income[item.provider_id])
        return response

    def render_change_form(self, request, context, add=False, change=False, form_url="", obj=None):
        if obj and obj.pk and not context.get("errors"):
            key = status(obj)
            context.update(current=STATES[key], code=key, join_label=join_label(obj))
        return super().render_change_form(request, context, add, change, form_url, obj)
