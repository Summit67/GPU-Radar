import json
from pathlib import Path

from django.db import migrations


def fill(apps, schema_editor):
    terms = json.loads(
        (Path(__file__).resolve().parents[1] / "data" / "affiliate_terms_20261222.json").read_text(
            encoding="utf8"
        )
    )
    defaults = {
        "selectel": "https://selectel.ru/about/partners-programm/",
        "novita-ai": "https://affiliates.novita.ai/",
    }
    programs = apps.get_model("radar", "Affiliate").objects.using(schema_editor.connection.alias)
    for obj in programs.select_related("provider"):
        slug = obj.provider.slug
        if (
            slug not in terms
            or obj.approved
            or obj.target
            or obj.proof
            or obj.conditions
            or obj.payout != "unknown"
        ):
            continue
        if obj.program and obj.program not in (defaults.get(slug), terms[slug].get("program")):
            continue
        changes = {
            k: v for k, v in terms[slug].items() if k in ("program", "payout") or not getattr(obj, k)
        }
        programs.filter(pk=obj.pk).update(**changes)


class Migration(migrations.Migration):
    dependencies = [("radar", "0007_referral_domains")]
    operations = [migrations.RunPython(fill, migrations.RunPython.noop)]
