import json
from pathlib import Path
from urllib.parse import urlsplit

from django.conf import settings
from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator, RegexValidator
from django.db import models as m
from django.db import transaction
from django.utils import timezone as tz

REG = json.loads((Path(__file__).parent / "data" / "registry.json").read_text(encoding="utf8"))


def domain(url):
    return (urlsplit(url).hostname or "").removeprefix("www.")


DOMAINS = {domain(r[2]) for r in REG}


def secure(url):
    try:
        port = urlsplit(url).port
    except ValueError as error:
        raise ValidationError("Укажите защищённую ссылку https://") from error
    if (
        not url.startswith("https://")
        or "\\" in url
        or "@" in urlsplit(url).netloc
        or port not in (None, 443)
        or not urlsplit(url).netloc.isascii()
    ):
        raise ValidationError("Укажите защищённую ссылку https://")


def allowed(url):
    secure(url)
    if domain(url) not in DOMAINS.union(settings.EXTRA_DOMAINS):
        raise ValidationError("Домен не разрешён")


# Only these named provider hosts can receive public referral redirects.
REFERRAL_HOSTS = {
    "vastai": {"cloud.vast.ai"},
    "runpod": {"console.runpod.io"},
    "gpu-mart": {"databasemart.com", "console.databasemart.com"},
    "thunder-compute": {"thundercompute.com", "console.thundercompute.com"},
    "selectel": {"my.selectel.ru"},
    "cherry-servers": {"portal.cherryservers.com"},
    "massed-compute": {"vm.massedcompute.com"},
}


def referral_url(url):
    secure(url)
    if not any(domain(url) in hosts for hosts in REFERRAL_HOSTS.values()):
        allowed(url)


def referral_domain(provider, url):
    return domain(url) in {
        domain(provider.site),
        *settings.EXTRA_DOMAINS,
        *REFERRAL_HOSTS.get(provider.slug, set()),
    }


def source_url(url):
    secure(url)
    trusted = DOMAINS.union(
        settings.EXTRA_DOMAINS,
        {
            "thundercompute.com",
            "lambda.com",
            "databasemart.com",
            "nvidia.com",
            "huggingface.co",
            "github.com",
            "comfy.org",
            "ollama.com",
            "vllm.ai",
            "openwebui.com",
            "cbr.ru",
            "ecb.europa.eu",
            "bankofengland.co.uk",
        },
    )
    if not any(host and (domain(url) == host or domain(url).endswith("." + host)) for host in trusted):
        raise ValidationError("Добавьте доверенный домен в EXTRA_DOMAINS")


def link(required=False, redirect=False, verbose_name=None):
    return m.URLField(
        verbose_name=verbose_name,
        max_length=1000,
        blank=not required,
        validators=[allowed if redirect else source_url],
    )


def choices(s):
    labels = dict(
        draft="Черновик",
        published="Опубликовано",
        disabled="Отключено",
        manual="Вручную",
        api="Через API",
        feed="Файл с данными",
        unknown="Не указано",
        conditional="Деньги при выполнении условий",
        cash="Деньги",
        credits="Бонусы на баланс",
        llm="Языковые модели",
        image="Изображения",
        video="Видео",
        tool="Инструмент",
        spot="Прерываемая",
        reserved="Резервирование",
        dedicated="Выделенная",
        yes="Есть",
        no="Нет",
        pending="На проверке",
        approved="Подтверждено",
        reversed="Отменено",
        privacy="Конфиденциальность",
        terms="Условия",
        contact="Контакты",
        about="О проекте",
    )
    labels.update(
        {
            "on-demand": "По запросу",
            "gpu-hour": "Час работы одной видеокарты",
            "instance-hour": "Час работы сервера",
            "instance-month": "Месяц работы сервера",
            "affiliate-disclosure": "Партнёрские ссылки",
        }
    )
    return [(v, labels.get(v, v)) for v in s.split()]


def short(**kw):
    return m.CharField(max_length=160, **kw)


def note(**kw):
    return m.TextField(blank=True, **kw)


def positive(**kw):
    return m.PositiveIntegerField(validators=[MinValueValidator(1)], **kw)


def price(**kw):
    return m.DecimalField(max_digits=20, decimal_places=8, validators=[MinValueValidator(0)], **kw)


def optional(cls, verbose_name=None):
    return cls(verbose_name=verbose_name, null=True, blank=True)


CURRENCIES = choices("USD EUR RUB GBP")
TYPES = choices("on-demand spot reserved dedicated")
UNITS = choices("gpu-hour instance-hour instance-month")


class Published(m.Model):
    status = short(
        verbose_name="Статус",
        choices=choices("draft published disabled"),
        default="draft",
        db_index=True,
    )
    ru = note(verbose_name="Описание на русском", help_text="Описание и ограничения на русском")
    en = note(
        verbose_name="Описание на английском", help_text="Английская версия для посетителей сайта"
    )

    class Meta:
        abstract = True


class Page(Published):
    name = short(
        verbose_name="Название",
    )
    slug = m.SlugField(verbose_name="Код в адресе страницы", unique=True, max_length=120)
    checked = m.DateField(verbose_name="Дата проверки", default=tz.localdate)
    seo_ru = short(verbose_name="Заголовок для поиска на русском", blank=True)
    seo_en = short(verbose_name="Заголовок для поиска на английском", blank=True)

    def __str__(self):
        return self.name

    class Meta:
        abstract = True


class Provider(Page):
    site = link(True, True, verbose_name="Сайт провайдера")
    pricing = link(
        verbose_name="Страница цен",
    )

    class Meta:
        verbose_name = "провайдер"
        verbose_name_plural = "Провайдеры"


class Integration(m.Model):
    provider = m.OneToOneField(Provider, on_delete=m.CASCADE, verbose_name="Провайдер")
    documentation = link(
        verbose_name="Документация",
    )
    mode = short(
        verbose_name="Способ обновления", choices=choices("manual disabled api feed"), default="manual"
    )
    interval_minutes = positive(verbose_name="Интервал в минутах", default=60)
    confirmed = m.BooleanField(verbose_name="Разрешение получено", default=False)
    permissions = note(
        verbose_name="Условия доступа",
        help_text="Запросы, лимиты, хранение и коммерческое использование, права на графику",
    )

    def __str__(self):
        return str(self.provider)

    class Meta:
        verbose_name = "подключение"
        verbose_name_plural = "Источники данных"


class Affiliate(m.Model):
    customer_goal = m.PositiveIntegerField(
        "Цель по клиентам",
        blank=True,
        null=True,
        validators=[MinValueValidator(1)],
        help_text="Сколько клиентов должны выполнить условия программы для перехода на денежные выплаты. Оставьте пустым, если такого порога нет.",
    )
    qualified = m.PositiveIntegerField(
        "Подтверждённые клиенты",
        blank=True,
        null=True,
        help_text="Общее число из кабинета партнёра за весь период. Пусто — данных нет. Ноль — проверено, клиентов пока нет.",
    )
    qualification = short(verbose_name="Условие для клиента", blank=True)
    cash_active = m.BooleanField(
        "Денежные выплаты уже подключены",
        default=False,
        help_text="Отметьте только после подтверждения партнёра. Уведомления о переходе прекратятся.",
    )
    progress_at = m.DateTimeField(null=True, editable=False, verbose_name="Данные обновлены")
    reminded_at = m.DateTimeField(null=True, editable=False, verbose_name="Напоминание отправлено")

    @property
    def reached(self):
        return bool(
            self.customer_goal and self.qualified is not None and self.qualified >= self.customer_goal
        )

    @transaction.atomic
    def save(self, *args, **kwargs):
        fields = kwargs.get("update_fields")
        if fields is not None and not set(fields).intersection(
            {"qualified", "customer_goal", "cash_active"}
        ):
            return super().save(*args, **kwargs)
        if self.pk:
            old = Affiliate.objects.select_for_update().filter(pk=self.pk).first()
            if old and self.qualified != old.qualified:
                self.progress_at = tz.now() if self.qualified is not None else None
            elif old:
                self.progress_at = old.progress_at
            if old:
                self.reminded_at = old.reminded_at
            if old and (
                old.customer_goal != self.customer_goal
                or old.cash_active != self.cash_active
                or not self.reached
            ):
                self.reminded_at = None
        elif self.qualified is not None:
            self.progress_at = tz.now()
        if fields is not None:
            kwargs["update_fields"] = set(fields) | {"progress_at", "reminded_at"}
        super().save(*args, **kwargs)

    provider = m.OneToOneField(Provider, on_delete=m.CASCADE, verbose_name="Провайдер")
    program = link(
        verbose_name="Страница программы",
    )
    signup = m.URLField("Регистрация или заявка", max_length=1000, blank=True, validators=[secure])
    commission = short(verbose_name="Комиссия", blank=True)
    minimum_payout = short(verbose_name="Минимальная выплата", blank=True)
    methods = short(verbose_name="Способы выплаты", blank=True)
    duration = short(verbose_name="Период начислений", blank=True)
    reviewed = optional(m.DateField, verbose_name="Условия проверены")
    target = m.URLField(
        "Ваша реферальная ссылка", blank=True, max_length=1000, validators=[referral_url]
    )
    approved = m.BooleanField(
        verbose_name="Включить партнёрскую ссылку",
        default=False,
        help_text="Договор и перенаправление подтверждены",
    )
    proof = link(
        verbose_name="Ссылка на подтверждение",
    )
    checked = optional(m.DateField, verbose_name="Дата проверки")
    expires = optional(m.DateTimeField, verbose_name="Действует до")
    payout = short(
        verbose_name="Вознаграждение",
        choices=choices("unknown cash conditional credits"),
        default="unknown",
    )
    conditions = note(
        verbose_name="Условия программы",
        help_text="Ставка, срок, ограничения рекламы и географии, способы выплат",
    )
    promo = short(verbose_name="Промокод", blank=True)

    def clean(self):
        if self.approved:
            errors = {}
            if not self.target:
                errors["target"] = "Вставьте свою реферальную ссылку."
            if not self.proof:
                errors["proof"] = "Добавьте ссылку на подтверждение участия."
            if not self.checked or self.checked > tz.localdate():
                errors["checked"] = "Укажите дату проверки не позднее сегодняшнего дня."
            if errors:
                raise ValidationError(errors)

    def __str__(self):
        return str(self.provider)

    class Meta:
        verbose_name = "партнёрская программа"
        verbose_name_plural = "Партнёрские программы"


class GPU(Page):
    family = short(verbose_name="Серия", db_index=True)
    form = short(
        verbose_name="Формат",
    )
    vram = positive(verbose_name="Видеопамять, ГБ", db_index=True)
    source = link(True, verbose_name="Источник")

    class Meta:
        verbose_name = "видеокарта"
        verbose_name_plural = "Видеокарты"


class AIModel(Page):
    task = short(verbose_name="Задача", choices=choices("llm image video tool"))
    params = optional(price, verbose_name="Параметры, млрд")
    active = optional(price, verbose_name="Активные параметры, млрд")
    architecture = short(verbose_name="Архитектура", blank=True)
    license = short(verbose_name="Лицензия", blank=True)
    engine = short(verbose_name="Движок", blank=True)
    layers = optional(positive, verbose_name="Слои")
    heads = optional(positive, verbose_name="Головки внимания")
    dimension = optional(positive, verbose_name="Размерность")
    source = link(True, verbose_name="Источник")

    class Meta:
        verbose_name = "модель ИИ"
        verbose_name_plural = "Модели ИИ"


class Article(Page):
    title_en = short(
        verbose_name="Заголовок на английском",
    )
    source = link(
        verbose_name="Источник",
    )
    faq = m.BooleanField(verbose_name="Частый вопрос", default=False)

    class Meta:
        verbose_name = "руководство"
        verbose_name_plural = "Руководства"


class Deal(Article):
    provider = m.ForeignKey(Provider, on_delete=m.PROTECT, verbose_name="Провайдер")
    expires = m.DateTimeField(
        verbose_name="Действует до",
    )
    verified = m.BooleanField(
        verbose_name="Проверено",
    )

    class Meta:
        verbose_name = "акция"
        verbose_name_plural = "Акции"


class Rate(m.Model):
    currency = short(verbose_name="Валюта", unique=True, choices=CURRENCIES[1:])
    per_usd = price(verbose_name="Курс к доллару", help_text="Единиц валюты за 1 USD")
    date = m.DateField(
        verbose_name="Дата",
    )
    source = link(True, verbose_name="Источник")

    def clean(self):
        if not self.per_usd or self.date and self.date > tz.localdate():
            raise ValidationError("Проверьте курс и дату")

    def __str__(self):
        return self.currency

    class Meta:
        verbose_name = "курс валюты"
        verbose_name_plural = "Курсы валют"


class Offer(Published):
    @transaction.atomic
    def save(self, *args, **kwargs):
        old = Offer.objects.select_for_update().filter(pk=self.pk).first() if self.pk else None
        super().save(*args, **kwargs)
        row = Offer.objects.get(pk=self.pk)
        if row.status != "published":
            return
        comparable = (
            old
            and old.status == "published"
            and all(
                getattr(old, k) == getattr(row, k)
                for k in (
                    "provider_id",
                    "external_id",
                    "currency",
                    "unit",
                    "gpu_id",
                    "region",
                    "count",
                    "kind",
                )
            )
        )
        if comparable and old.price == row.price:
            return
        PriceHistory.objects.create(
            provider=row.provider,
            code=row.external_id,
            gpu=f"{row.count} × {row.gpu.name}"[:160],
            region=row.region,
            unit=row.unit,
            currency=row.currency,
            previous=old.price if comparable else None,
            current=row.price,
            source=row.source,
        )

    provider = m.ForeignKey(Provider, on_delete=m.PROTECT, verbose_name="Провайдер")
    external_id = short(
        verbose_name="Код тарифа у провайдера",
    )
    gpu = m.ForeignKey(GPU, on_delete=m.PROTECT, verbose_name="Видеокарта")
    count = positive(verbose_name="Количество видеокарт", default=1, db_index=True)
    region = short(verbose_name="Регион", blank=True, db_index=True)
    cpu = optional(positive, verbose_name="Ядра процессора")
    ram = optional(positive, verbose_name="Оперативная память, ГБ")
    disk = optional(m.PositiveIntegerField, verbose_name="Диск, ГБ")
    kind = short(verbose_name="Тип аренды", choices=TYPES, db_index=True)
    unit = short(verbose_name="Единица оплаты", choices=UNITS)
    price = optional(price, verbose_name="Цена")
    currency = short(verbose_name="Валюта", choices=CURRENCIES)
    payment = short(verbose_name="Способы оплаты", blank=True)
    available = short(
        verbose_name="Доступность", choices=choices("yes no unknown"), default="unknown", db_index=True
    )
    source = link(True, verbose_name="Источник")
    updated = m.DateTimeField(verbose_name="Обновлено", default=tz.now)
    success = m.DateTimeField(verbose_name="Последняя запись", auto_now=True)
    until = m.DateTimeField(verbose_name="Актуально до", db_index=True)
    override_until = optional(m.DateTimeField, verbose_name="Ручные настройки до")

    class Meta:
        verbose_name = "тариф"
        verbose_name_plural = "Цены и предложения"
        constraints = [m.UniqueConstraint(fields=["provider", "external_id"], name="unique_offer")]
        indexes = [m.Index(fields=["currency", "price"])]

    def clean(self):
        if self.updated and (self.updated > tz.now() or self.until and self.until <= self.updated):
            raise ValidationError("Проверьте даты обновления и окончания")

    def __str__(self):
        return f"{self.provider} · {self.count} × {self.gpu}"

    @property
    def stale(self):
        return self.until <= tz.now()


class Event(m.Model):
    time = m.DateTimeField(verbose_name="Дата и время", auto_now_add=True, db_index=True)
    provider = m.ForeignKey(Provider, on_delete=m.SET_NULL, null=True, verbose_name="Провайдер")

    def __str__(self):
        return f"{self._meta.verbose_name.capitalize()} №{self.pk} · {self.provider or '—'}"

    class Meta:
        abstract = True


class Click(Event):
    offer = m.ForeignKey(Offer, null=True, on_delete=m.SET_NULL, verbose_name="Тариф")
    path = short(
        verbose_name="Страница перехода",
    )
    channel = short(
        verbose_name="Канал",
    )
    campaign = short(
        verbose_name="Кампания",
    )
    affiliate = m.BooleanField(
        verbose_name="Партнёрская ссылка",
    )

    class Meta:
        verbose_name = "переход"
        verbose_name_plural = "Переходы"


class Conversion(Event):
    reference = short(verbose_name="Номер операции", unique=True)
    state = short(verbose_name="Статус начисления", choices=choices("pending approved reversed"))
    amount = price(
        verbose_name="Сумма",
    )
    currency = short(verbose_name="Валюта", choices=CURRENCIES)
    channel = short(verbose_name="Канал", blank=True)
    report = short(verbose_name="Отчёт партнёра", help_text="Ссылка или номер подтверждённого отчёта")

    class Meta:
        verbose_name = "начисление"
        verbose_name_plural = "Доходы и начисления"


class SyncRun(Event):
    result = short(
        verbose_name="Результат",
    )

    class Meta:
        verbose_name = "обновление"
        verbose_name_plural = "Журнал обновлений"


class Info(Published):
    slug = short(
        verbose_name="Код в адресе страницы",
        unique=True,
        choices=choices("privacy terms contact about affiliate-disclosure"),
    )

    def __str__(self):
        return self.get_slug_display()

    class Meta:
        verbose_name = "страница"
        verbose_name_plural = "Страницы сайта"


class Config(m.Model):
    ai_chat = m.BooleanField("ИИ-консультант", default=False)
    owner = short(verbose_name="Владелец", blank=True)
    email = m.EmailField(verbose_name="Электронная почта", blank=True)
    ga = short(
        verbose_name="Идентификатор Google Аналитики",
        blank=True,
        validators=[RegexValidator(r"^G-[A-Z0-9]+$")],
    )
    metrika = short(
        verbose_name="Номер счётчика Яндекс Метрики",
        blank=True,
        validators=[RegexValidator(r"^[0-9]+$")],
    )

    def __str__(self):
        return "GPU Radar"

    class Meta:
        verbose_name = "настройка сайта"
        verbose_name_plural = "Настройки сайта"


class BudgetMonth(m.Model):
    month = m.DateField(primary_key=True)

    class Meta:
        verbose_name = "расчётный месяц"
        verbose_name_plural = "Расчётные месяцы"


class ChatTurn(m.Model):
    time = m.DateTimeField(default=tz.now, db_index=True)
    visitor = m.CharField(max_length=32, db_index=True)
    dialog = m.CharField(max_length=32)
    task = m.CharField(max_length=20, blank=True)
    gpu = m.CharField(max_length=120, blank=True)
    providers = m.JSONField(default=list)
    status = m.CharField(max_length=20, default="local")
    tokens = m.PositiveIntegerField(default=0)
    # Millionths of RUB, including reservations until usage is known.
    amount = m.PositiveBigIntegerField(default=0)

    class Meta:
        verbose_name = "сообщение"
        verbose_name_plural = "Статистика сообщений"


class Review(Event):
    kind = short(choices=[("offer", "Тариф"), ("deal", "Акция")], verbose_name="Объект")
    key = short(verbose_name="Код")
    target = m.PositiveBigIntegerField(null=True, verbose_name="Исходная запись")
    origin = short(verbose_name="Источник заявки")
    before = m.JSONField(verbose_name="До")
    after = m.JSONField(verbose_name="После")
    state = short(
        choices=[
            ("pending", "Ожидает"),
            ("approved", "Подтверждено"),
            ("rejected", "Отклонено"),
            ("stale", "Устарело"),
        ],
        default="pending",
        db_index=True,
        verbose_name="Статус",
    )
    deadline = m.DateTimeField(verbose_name="Решить до")
    notified = m.DateTimeField(null=True, verbose_name="Отправлено")
    decided = m.DateTimeField(null=True, verbose_name="Обработано")

    class Meta:
        verbose_name = "заявка"
        verbose_name_plural = "Согласования в Telegram"
        ordering = ["-time"]
        constraints = [
            m.UniqueConstraint(
                fields=["provider", "kind", "key"],
                condition=m.Q(state="pending"),
                name="one_pending_review",
            )
        ]


class PriceHistory(Event):
    code = short(verbose_name="Код тарифа")
    gpu = short(verbose_name="GPU")
    region = short(verbose_name="Регион")
    unit = short(choices=UNITS, verbose_name="Единица")
    currency = short(verbose_name="Валюта")
    previous = optional(price, verbose_name="Старая цена")
    current = optional(price, verbose_name="Новая цена")
    source = link(verbose_name="Источник")

    class Meta:
        verbose_name = "изменение цены"
        verbose_name_plural = "История цен"
        ordering = ["-time"]


class DailyReport(m.Model):
    day = m.DateField(primary_key=True, verbose_name="Дата сводки")
    sent = m.DateTimeField(null=True, verbose_name="Отправлена")

    class Meta:
        verbose_name = "сводка"
        verbose_name_plural = "Ежедневные сводки"
