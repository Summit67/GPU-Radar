import csv
import io
import time

from django.core.exceptions import ValidationError
from django.db import transaction
from django.forms import modelform_factory
from django.utils import timezone

from radar.integrations.reviews import propose
from radar.models import GPU, Deal, Integration, Offer, Provider, SyncRun

FIELDS = [f.name for f in Offer._meta.fields if f.editable and f.name != "id"]
Form = modelform_factory(Offer, fields=FIELDS)


def parse(raw):
    reader = csv.DictReader(io.StringIO(raw))
    if reader.fieldnames != FIELDS:
        raise ValueError("Проверьте заголовок CSV")
    seen = set()
    rows = []
    for i, row in enumerate(reader, 2):
        try:
            if i > 501 or None in row or None in row.values():
                raise ValueError("Лимит 500 строк, проверьте число колонок")
            p = Provider.objects.get(slug=row["provider"])
            g = GPU.objects.get(slug=row["gpu"])
            key = p.pk, row["external_id"].strip()
            if key in seen:
                raise ValueError("Повтор external_id")
            seen.add(key)
            obj = Offer.objects.filter(provider=p, external_id=key[1]).first()
            if obj and obj.override_until and obj.override_until > timezone.now():
                raise ValueError("Ручная корректировка защищена")
            form = Form(dict(row, provider=p.pk, gpu=g.pk), instance=obj)
            if not form.is_valid():
                raise ValueError(form.errors.as_text())
            rows.append(form.save(commit=False))
        except (Provider.DoesNotExist, GPU.DoesNotExist, ValueError, ValidationError) as ex:
            raise ValueError(f"Строка {i} — {ex}") from ex
    if not rows:
        raise ValueError("Нет строк")
    return rows


ADAPTERS: dict[str, object] = {}


def candidate(provider, item, kind):
    model = Offer if kind == "offer" else Deal
    field = "external_id" if kind == "offer" else "slug"
    obj = model.objects.select_for_update().filter(provider=provider, **{field: item[field]}).first()
    if obj and kind == "offer" and obj.override_until and obj.override_until > timezone.now():
        return None
    obj = obj or model(provider=provider)
    fields = {f.name for f in model._meta.concrete_fields if f.editable and not f.primary_key}
    for key, value in item.items():
        if key not in fields or key in ("provider", "override_until"):
            raise ValueError
        setattr(obj, key, value)
    return obj


def sync(integration, sleep=time.sleep):
    p = integration.provider
    adapter = ADAPTERS.get(p.slug)
    if not (adapter and integration.confirmed and integration.mode in ("api", "feed")):
        return SyncRun.objects.create(provider=p, result="disabled / manual")
    for attempt in range(3):
        try:
            adapter.fetch_capabilities(timeout=8)
            offers = list(adapter.fetch_offers(timeout=12))
            deals = (
                list(adapter.fetch_deals(timeout=12)) if hasattr(type(adapter), "fetch_deals") else []
            )
            with transaction.atomic():
                Provider.objects.select_for_update().get(pk=p.pk)
                for kind, items in (("offer", offers), ("deal", deals)):
                    for item in items:
                        obj = candidate(p, item, kind)
                        if obj is not None:
                            propose(obj, "API")
            result = "ok"
            break
        except Exception as e:
            status = getattr(e, "status", 0)
            result = str(status) if status else type(e).__name__
            if not (isinstance(e, TimeoutError) or status == 429 or status >= 500) or attempt == 2:
                break
            sleep(2**attempt)
    return SyncRun.objects.create(provider=p, result=result)


def schedule():
    for item in Integration.objects.filter(
        confirmed=True, mode__in=["api", "feed"], provider__status="published"
    ):
        last = SyncRun.objects.filter(provider=item.provider).order_by("-time").first()
        if not last or (timezone.now() - last.time).total_seconds() >= 60 * item.interval_minutes:
            sync(item)
