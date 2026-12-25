"""Immutable proposals. Only the owner's callback can publish a pending revision."""

from datetime import timedelta
from decimal import Decimal

from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.utils.timezone import now

from radar.models import Deal, Offer, Provider, Review


def snapshot(obj):
    if obj is None:
        return {}
    result = {}
    for f in obj._meta.concrete_fields:
        if f.primary_key or not f.editable:
            continue
        v = getattr(obj, f.attname)
        result[f.attname] = (
            str(v.quantize(Decimal(".00000001")))
            if isinstance(v, Decimal)
            else (v.isoformat() if hasattr(v, "isoformat") else v)
        )
    return result


def restore(obj, data):
    for f in obj._meta.concrete_fields:
        if f.attname in data:
            setattr(obj, f.attname, f.to_python(data[f.attname]))
    return obj


def expire():
    Review.objects.filter(state="pending", deadline__lte=now()).update(state="stale", decided=now())


def finish(row, state):
    row.state = state
    row.decided = now()
    row.save(update_fields=["state", "decided"])


def validate(obj):
    obj.full_clean()
    if obj.status == "published":
        if not obj.source or (isinstance(obj, Deal) and not obj.verified):
            raise ValidationError("Укажите источник и подтвердите проверку акции.")
        if (obj.until if isinstance(obj, Offer) else obj.expires) <= now():
            raise ValidationError("Срок действия истёк.")
        if obj.provider.status != "published" or (
            isinstance(obj, Offer) and obj.gpu.status != "published"
        ):
            raise ValidationError("Провайдер и видеокарта должны быть опубликованы.")


@transaction.atomic
def propose(obj, origin):
    Provider.objects.select_for_update().get(pk=obj.provider_id)
    validate(obj)
    offer = isinstance(obj, Offer)
    key = obj.external_id if offer else obj.slug
    old = type(obj).objects.select_for_update().get(pk=obj.pk) if obj.pk else None
    if old and (old.provider_id != obj.provider_id or (old.external_id if offer else old.slug) != key):
        raise ValidationError("Создайте отдельную запись для другого провайдера или кода.")
    before, after = snapshot(old), snapshot(obj)
    qs = Review.objects.filter(provider=obj.provider, kind="offer" if offer else "deal", key=key)
    prev = qs.select_for_update().order_by("-pk").first()

    def terms(values):
        return (
            {k: v for k, v in values.items() if k not in ("updated", "checked")}
            if origin == "API"
            else values
        )

    if prev and prev.state == "pending":
        if prev.deadline > now() and origin == "API" and prev.origin != "API":
            return prev
        if (
            prev.before == before
            and terms(prev.after) == terms(after)
            and prev.deadline > now()
            and prev.origin == origin
        ):
            return prev
        finish(prev, "stale")
    if terms(before) == terms(after):
        return None
    if (
        origin == "API"
        and prev
        and prev.state == "rejected"
        and terms(prev.after) == terms(after)
        and prev.before == before
    ):
        return None
    deadline = now() + timedelta(hours=24)
    if obj.status == "published":
        deadline = min(deadline, obj.until if offer else obj.expires)
    return Review.objects.create(
        provider=obj.provider,
        kind="offer" if offer else "deal",
        key=key,
        target=obj.pk,
        before=before,
        after=after,
        origin=origin,
        deadline=deadline,
    )


def refresh(row):
    from radar.integrations.services import ADAPTERS, candidate
    from radar.models import Integration

    if (
        not row.provider_id
        or not Integration.objects.filter(
            provider_id=row.provider_id, confirmed=True, mode__in=["api", "feed"]
        ).exists()
    ):
        return False
    adapter = ADAPTERS.get(row.provider.slug)
    if not adapter:
        return False
    raw = adapter.fetch_offers(timeout=12) if row.kind == "offer" else adapter.fetch_deals(timeout=12)
    field = "external_id" if row.kind == "offer" else "slug"
    matches = [item for item in raw if item[field] == row.key]
    if not matches:
        Review.objects.filter(pk=row.pk, state="pending").update(state="stale", decided=now())
        return False
    if len(matches) != 1:
        return False
    with transaction.atomic():
        Provider.objects.select_for_update().get(pk=row.provider_id)
        if not Review.objects.filter(pk=row.pk, state="pending").exists():
            return False
        obj = candidate(row.provider, matches[0], row.kind)
        if obj is None:
            return False
        validate(obj)
        current = snapshot(obj)
        if any(v != row.after.get(k) for k, v in current.items() if k not in ("updated", "checked")):
            propose(obj, "API")
            return False
    return True


def decide(pk, approve):
    row = Review.objects.filter(pk=pk).first()
    if not row or row.state != "pending":
        return "Заявка уже закрыта или не найдена."
    if approve and row.origin == "API" and row.deadline > now():
        try:
            if not refresh(row):
                return "Источник изменился или недоступен. Публикации нет. Проверьте /pending."
        except Exception:
            return "Не удалось перепроверить источник. Попробуйте позже через /pending."
    with transaction.atomic():
        Provider.objects.select_for_update().filter(pk=row.provider_id).first()
        row = Review.objects.select_for_update().get(pk=pk)
        if row.state != "pending":
            return "Заявка уже закрыта."
        if not row.provider_id or row.deadline <= now():
            finish(row, "stale")
            return "Срок заявки истёк. Сайт не изменён."
        if not approve:
            finish(row, "rejected")
            return "Отклонено. Сайт не изменён."
        cls = Offer if row.kind == "offer" else Deal
        obj = cls.objects.select_for_update().filter(pk=row.target).first() if row.target else None
        if snapshot(obj) != row.before or (
            row.origin == "API"
            and isinstance(obj, Offer)
            and obj.override_until
            and obj.override_until > now()
        ):
            finish(row, "stale")
            return "Запись изменилась. Требуется новая проверка."
        try:
            with transaction.atomic():
                obj = restore(obj or cls(), row.after)
                validate(obj)
                obj.save()
        except (ValidationError, IntegrityError, ValueError):
            finish(row, "stale")
            return "Данные устарели или не прошли проверку. Не опубликовано."
        finish(row, "approved")
        return "Подтверждено. Каталог обновлён."
