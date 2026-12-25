import csv
import io
import json
from datetime import timedelta
from decimal import Decimal as D
from unittest.mock import Mock, patch

from django.contrib.admin.models import LogEntry
from django.contrib.auth.models import Group, User
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.core.management import call_command
from django.test import Client, SimpleTestCase, TestCase, override_settings
from django.utils.timezone import now

from radar import models as m
from radar.calculators.calc import advisor, rental, vram
from radar.catalog import filters
from radar.integrations.services import FIELDS, parse, sync


class Calculations(SimpleTestCase):
    def test_money(self):
        d = dict(rate="0.20", count=2, days=30, hours=4)
        self.assertEqual(rental(d)["total"], "48.00")
        self.assertEqual(rental(dict(d, unit="instance-hour"))["total"], "24.00")
        self.assertEqual(
            rental(
                dict(
                    d,
                    storage=".1",
                    size=10,
                    period=2,
                    fixed=1,
                    network=".5",
                    traffic=2,
                    discount=10,
                    tax=20,
                )
            )["total"],
            "56.16",
        )

    def test_invalid(self):
        for k, v in [
            ("count", 1.5),
            ("count", 0),
            ("days", -1),
            ("rate", "NaN"),
            ("rate", "Infinity"),
            ("rate", "1e500"),
            ("hours", 25),
            ("fixed", -1),
        ]:
            with self.assertRaises(ValueError):
                rental({"rate": 1, k: v})

    def test_memory(self):
        self.assertEqual(vram(dict(params=7))["weights"], 3.5)
        self.assertAlmostEqual(vram(dict(params=7, memory="GiB"))["weights"], 3.26, 2)
        self.assertEqual(vram(dict(params=7, count=2))["parts"], 1)
        self.assertEqual(vram(dict(params=7, count=2, shard="yes"))["parts"], 2)
        self.assertGreater(
            vram(dict(params=7, context=8192))["recommended"], vram(dict(params=7))["recommended"]
        )

    def test_advisor(self):
        self.assertEqual(advisor(dict(task="video", peak=10, seconds=10))["recommended"], 25)
        self.assertGreater(
            advisor(dict(task="train", params=7))["minimum"],
            advisor(dict(task="tune", params=7))["minimum"],
        )


@override_settings(VAST_LIVE=False)
class Integration(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed")
        cls.p = m.Provider.objects.get(slug="runpod")
        cls.g = m.GPU.objects.get(slug="rtx-4090")
        for i in range(6):
            m.Offer.objects.create(
                provider=cls.p,
                gpu=cls.g,
                external_id=str(i),
                status="published",
                region="EU",
                kind="spot" if i == 3 else "on-demand",
                price=D("0.20") + i,
                count=2,
                unit="gpu-hour",
                available="yes",
                currency="USD",
                source=cls.p.site,
                until=now() + timedelta(hours=-1 if i == 5 else 2),
            )
        cls.user = User.objects.create(username="editor", is_staff=True)
        cls.user.groups.add(Group.objects.get(name="editor"))

    def setUp(self):
        cache.clear()

    def test_search(self):
        self.assertEqual(len(filters(dict(region="EU", vram=24, max=1, kind="on-demand"), "USD")), 1)
        self.assertFalse(filters(dict(region="JP"), "USD"))
        self.assertEqual(len(filters({}, "USD")), 5)
        self.assertTrue(filters({"expired": 1}, "USD")[-1].stale)
        self.assertEqual(self.client.get("/api/offers?limit=100").status_code, 400)
        self.assertEqual(self.client.get("/api/offers?min=-1").status_code, 400)

    def test_currency(self):
        self.assertEqual(filters({}, "GBP")[0].money, "USD")
        m.Rate.objects.create(currency="GBP", per_usd=D(".8"), source=self.p.site, date=now().date())
        row = filters({}, "GBP")[0]
        self.assertEqual(row.cost, D(".32"))
        self.assertContains(self.client.get("/en/offers?cur=GBP"), "0.32 GBP")

    def test_compare(self):
        ids = ",".join(str(x.pk) for x in m.Offer.objects.order_by("pk")[:4])
        r = self.client.get("/en/compare?ids=" + ids)
        self.assertContains(r, "Lowest in group", count=1)
        self.assertContains(r, 'class="card offer"', count=4)
        self.assertEqual(self.client.get("/en/compare?ids=1,2,3,4,5").status_code, 400)

    def test_click(self):
        a = self.p.affiliate
        a.target = a.proof = self.p.site
        a.approved = True
        a.checked = now().date()
        a.save()
        self.assertContains(self.client.get("/ru/providers/runpod"), "sponsored")
        self.assertEqual(self.client.get("/go/runpod?url=https://example.org").status_code, 400)
        self.assertEqual(
            self.client.get("/go/runpod?from=/ru/offers&ut" + "m_source=qa")["Location"], self.p.site
        )
        self.assertTrue(m.Click.objects.get().affiliate)
        self.assertEqual(m.Conversion.objects.count(), 0)
        a.target = "https://example.org"
        a.save()
        self.assertEqual(self.client.get("/go/runpod").status_code, 400)

    def test_assistant_login_redirect(self):
        from secrets import token_urlsafe

        path = "/admin/assistant/"
        login = "/admin/login/?next=/admin/assistant/"
        self.assertRedirects(self.client.get(path), login)
        self.assertRedirects(self.client.get(path.rstrip("/")), login.rstrip("/"))
        password = token_urlsafe()
        admin = User.objects.create_superuser(username="test-admin", password=password)
        response = self.client.post(
            login, {"username": admin.username, "password": password, "next": path}, follow=True
        )
        self.assertRedirects(response, path)
        self.assertContains(response, "Оценка по токенам")

    def test_permissions(self):
        self.assertEqual(self.client.get("/admin/radar/offer/").status_code, 403)
        self.client.force_login(self.user)
        self.assertEqual(self.client.get("/admin/radar/offer/").status_code, 200)
        self.assertEqual(self.client.get("/admin/radar/affiliate/").status_code, 403)
        self.assertEqual(self.client.get("/admin/auth/user/").status_code, 403)

    @override_settings(TELEGRAM_REVIEW=False)
    def test_csv(self):
        stream = io.StringIO()
        writer = csv.DictWriter(stream, FIELDS)
        writer.writeheader()
        writer.writerow(
            dict(
                provider=self.p.slug,
                gpu=self.g.slug,
                external_id="csv",
                count=1,
                status="published",
                unit="gpu-hour",
                kind="spot",
                available="yes",
                currency="USD",
                price="0.20",
                updated="2025-01-01 00:00:00",
                until="2031-01-01 00:00:00",
                source=self.p.site,
            )
        )
        raw = stream.getvalue()
        self.client.force_login(self.user)
        path = "/admin/report/"
        response = self.client.post(path, dict(file=SimpleUploadedFile("a.csv", raw.encode())))
        self.assertContains(response, "Записать все")
        self.assertEqual(m.Offer.objects.count(), 6)
        self.client.post(path, dict(raw=raw + "bad", confirm="1"))
        self.assertEqual(m.Offer.objects.count(), 6)
        with override_settings(TELEGRAM_REVIEW=True):
            self.client.post(path, dict(raw=raw, confirm="1"))
            self.assertEqual(m.Offer.objects.count(), 6)
            self.assertTrue(m.Review.objects.filter(key="csv", origin="CSV", state="pending").exists())
        self.client.post(path, dict(raw=raw, confirm="1"))
        self.assertEqual(m.Offer.objects.count(), 7)
        self.assertEqual(LogEntry.objects.count(), 1)
        self.assertTrue(parse(raw)[0].pk)

    def test_sync(self):
        i = self.p.integration
        i.confirmed = True
        i.mode = "api"
        for error in (TimeoutError(), RuntimeError()):
            if isinstance(error, RuntimeError):
                error.status = 429
            adapter = Mock()
            adapter.fetch_offers.side_effect = error
            with patch.dict("radar.integrations.services.ADAPTERS", {self.p.slug: adapter}):
                run = sync(i, lambda n: None)
                self.assertIn(run.result, ("TimeoutError", "429"))
                self.assertEqual(adapter.fetch_offers.call_count, 3)
                self.assertEqual(m.Offer.objects.count(), 6)
                self.assertEqual(self.client.get("/en/providers/vastai").status_code, 200)

    def test_api(self):
        for name, d in [("rental", dict(rate=0.2)), ("vram", dict(params=7))]:
            self.assertEqual(
                self.client.post(
                    "/api/calculators/" + name, json.dumps(d), content_type="application/json"
                ).status_code,
                200,
            )
        r = self.client.post(
            "/api/advisor",
            json.dumps(dict(task="llm", params=7, shard="yes", count=2, budget=1)),
            content_type="application/json",
        )
        self.assertEqual(len(r.json()["offers"]), 1)

    def test_sitemap(self):
        import xml.etree.ElementTree as ET

        xml = self.client.get("/sitemap.xml")
        self.assertNotContains(xml, "/admin")
        for node in ET.fromstring(xml.content):
            path = "/" + node[0].text.split("/", 3)[3]
            r = self.client.get(path)
            self.assertContains(r, 'hreflang="en"')
            self.assertContains(r, 'rel="canonical"')

    def test_contract_expiry_and_audit(self):
        a = self.p.affiliate
        superuser = User.objects.create(username="manager", is_staff=True, is_superuser=True)
        self.client.force_login(superuser)
        url = f"/admin/radar/affiliate/{a.pk}/change/"
        data = dict(
            provider=self.p.pk,
            target=self.p.site,
            proof=self.p.site,
            approved="on",
            checked=now().date().isoformat(),
            payout="unknown",
            _save="Save",
        )
        self.assertEqual(self.client.post(url, data).status_code, 302)
        self.assertContains(self.client.get("/ru/providers/runpod"), "sponsored")
        self.assertTrue(LogEntry.objects.filter(user=superuser).exists())
        a.refresh_from_db()
        a.expires = now() - timedelta(days=1)
        a.save()
        self.assertNotContains(self.client.get("/ru/providers/runpod"), "sponsored")

    def test_load_offer(self):
        o = m.Offer.objects.get(external_id="0")
        self.assertContains(
            self.client.get("/en/tools/rental-calculator", {"offer": o.pk}), "48.00 USD"
        )
        self.assertContains(
            self.client.get("/ru/tools/rental-calculator", {"offer": o.pk}), "48,00 USD"
        )

    def test_expiry(self):
        self.assertEqual(self.client.get("/api/offers?expired=1").json()["total"], 6)
        self.assertContains(self.client.get("/ru/offers?expired=1"), "Устарело")
        self.p.status = "disabled"
        self.p.save()
        self.assertEqual(self.client.get("/api/offers").json()["total"], 0)
        self.assertEqual(self.client.get("/go/runpod").status_code, 404)

    def test_admin_csrf(self):
        c = Client(enforce_csrf_checks=True)
        c.force_login(self.user)
        self.assertEqual(c.post("/admin/report/", {}).status_code, 403)

    def ask(self, text, state="", **kw):
        response = self.client.post(
            "/api/chat",
            json.dumps(dict(message=text, state=state, **kw)),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 200)
        return response.json()

    def test_chat_memory(self):
        result = self.ask("Хочу Llama 8B по 2 часа в день")
        self.assertIn("4 bit", result["choices"])
        result = self.ask("4 bit", result["state"])
        self.assertIn("4.0 GB", result["message"])
        self.assertIn("Проверенных тарифов", result["message"])
        self.assertFalse(any(x["url"].startswith("/go/") for x in result["links"]))
        result = self.ask("0,20 USD/ч", result["state"])
        self.assertIn("12.00 USD", result["message"])

    def test_chat_pricing(self):
        msg = "Сколько стоит 2 GPU по 0.20 USD за час 4 часа в день 30 дней"
        self.assertIn("48.00 USD", self.ask(msg)["message"])
        self.assertIn("24.00 USD", self.ask(msg + " за инстанс")["message"])
        self.assertIn("20.00 USD", self.ask("$0.20 per hour 100 hours per month", lang="en")["message"])

    def test_chat_sources(self):
        result = self.ask("Самая дешёвая видеокарта 2 GPU 24 ГБ бюджет 1 USD 1 час")
        links = [a for a in result["links"] if a["url"].startswith("/go/")]
        self.assertEqual(len(links), 1)
        self.assertIn("0.40 USD", links[0]["label"])
        self.assertFalse(m.Click.objects.exists())
        self.assertEqual(self.client.get(links[0]["url"]).status_code, 302)
        self.assertEqual(m.Click.objects.count(), 1)
        self.assertFalse(m.Conversion.objects.exists())

    def test_chat_video(self):
        q = self.ask("Хочу видео, бюджет 3000 рублей в месяц")
        q = self.ask("24 GB", q["state"])
        q = self.ask("4 часа в день", q["state"])
        self.assertIn("25.000 RUB", q["message"])

    def test_chat_validation(self):
        for data in [
            {"message": "x", "state": "forged"},
            {"message": "x" * 601},
            {"message": "-2 GPU 24 GB"},
        ]:
            self.assertEqual(
                self.client.post(
                    "/api/chat", json.dumps(data), content_type="application/json"
                ).status_code,
                400,
            )
        c = Client(enforce_csrf_checks=True)
        self.assertEqual(c.post("/api/chat", "{}", content_type="application/json").status_code, 403)

    @patch("radar.assistant.interpret.configured", return_value=True)
    @patch(
        "radar.assistant.interpret.external", return_value={"task": "llm", "params": "7", "bits": "4"}
    )
    def test_admin_chat_switch(self, api, configured):
        url = "/admin/assistant/"
        self.client.force_login(self.user)
        payload = {"action": "save_chat", "ai_chat": "on"}
        self.assertEqual(self.client.post(url, payload).status_code, 403)
        self.ask("help", external=True)
        api.assert_not_called()
        self.user.is_superuser = True
        self.user.save()
        self.assertRedirects(self.client.post(url, payload), url)
        for path in ["/ru", "/en"]:
            self.assertNotContains(self.client.get(path), 'id="external"')
        self.assertIn("3.5 GB", self.ask("help")["message"])
        api.assert_called_once()
        self.assertRedirects(self.client.post(url, {"action": "save_chat"}), url)
        self.ask("help", external=True)
        api.assert_called_once()

    @patch.dict(
        "os.environ",
        AI_CHAT="1",
        AI_PROVIDER="yandex",
        YANDEX_FOLDER_ID="test-folder",
        YANDEX_API_KEY="test-only",
        AI_DAILY_LIMIT="5",
    )
    @patch("radar.assistant.interpret.HTTPSConnection")
    def test_yandex(self, connect):
        from radar.assistant import interpret

        cache.clear()
        m.Config.objects.update(ai_chat=True)
        self.assertTrue(interpret.enabled())
        for path in ("/ru", "/en"):
            page = self.client.get(path)
            self.assertNotContains(page, "Yandex AI Studio")
            self.assertNotContains(page, "test-only")
            self.assertContains(page, f"{path}/privacy")
        self.ask("LLM", task="llm")
        connect.assert_not_called()
        response = connect.return_value.getresponse.return_value
        response.status = 200
        fields = {"params": 7, "bits": 4, "task": "llm", "url": "ignored", "budget": True}
        response.read.return_value = json.dumps(
            {"choices": [{"message": {"content": json.dumps(fields)}}]}
        )
        self.assertEqual(interpret.external("help"), {"params": "7", "bits": "4", "task": "llm"})
        connect.assert_called_with("ai.api.cloud.yandex.net", timeout=12)
        _, path, body, headers = connect.return_value.request.call_args.args
        self.assertEqual(path, "/v1/chat/completions")
        self.assertEqual(headers["Authorization"], "Bearer test-only")
        self.assertEqual(json.loads(body)["messages"][-1]["content"], "help")
        response.read.return_value = '{"choices":[]}'
        self.assertEqual(interpret.external("help"), {})
        response.status = 403
        self.assertEqual(interpret.external("help"), {})

    @patch.dict(
        "os.environ",
        AI_CHAT="1",
        AI_PROVIDER="yandex",
        YANDEX_API_KEY="fake",
        YANDEX_FOLDER_ID="folder",
        YANDEX_MODEL="yandexgpt-5.1",
    )
    @patch("radar.assistant.interpret.HTTPSConnection")
    def test_ai_budget_and_context(self, conn):
        from radar.assistant import meter

        m.Config.objects.update(ai_chat=True)

        response = conn.return_value.getresponse.return_value
        response.status = 200
        response.read.return_value = json.dumps(
            dict(
                usage=dict(total_tokens=500),
                choices=[dict(message=dict(content=json.dumps(dict(advice="Проверьте размер кеша."))))],
            )
        )
        first = self.ask("LLM 7B", external=True)
        second = self.ask("Хочу 4 bit для чата", first["state"], external=True)
        self.assertIn("3.5 GB", second["message"])
        self.assertIn("Проверьте размер кеша", second["message"])
        self.assertIn(
            "LLM 7B", json.loads(conn.return_value.request.call_args.args[2])["messages"][0]["content"]
        )
        self.assertEqual(meter.total(m.ChatTurn.objects.all()), 800000)
        self.assertEqual(m.ChatTurn.objects.values("dialog").distinct().count(), 1)
        for cap, value in [("PER_VISITOR", 2), ("DAY", 900000), ("MONTH", 900000)]:
            with patch.object(meter, cap, value):
                result = self.ask("LLM 7B 4 bit", external=True)
                self.assertIn("Лимит", result["notice"])
                self.assertIn("3.5 GB", result["message"])
        quick = self.ask("Давай 4 бита.", first["state"], external=True)
        self.assertIn("3.5 GB", quick["message"])
        self.assertEqual(conn.call_count, 2)
        response.status = 503
        self.assertIn("недоступен", self.ask("LLM 7B", external=True)["notice"])
        self.assertGreater(m.ChatTurn.objects.get(status="error").amount, 0)
        self.client.force_login(self.user)
        self.assertEqual(self.client.get("/admin/assistant/").status_code, 403)
        self.user.is_superuser = True
        self.user.save()
        self.assertContains(self.client.get("/admin/assistant/"), "Оценка по токенам")

    def test_partner_console(self):
        self.client.force_login(self.user)
        base = "/admin/radar/affiliate/"
        self.assertNotContains(self.client.get("/admin/"), "Управлять ссылками")
        self.assertEqual(self.client.get(base).status_code, 403)
        self.user.is_superuser = True
        self.user.save()
        self.assertContains(self.client.get("/admin/"), "Управлять ссылками")
        url = base + str(self.p.affiliate.pk) + "/change/"
        form = self.client.get(url)
        self.assertContains(form, "Ваша реферальная ссылка")
        payload = {"target": self.p.site + "/?test=1", "payout": "cash", "_save": "1"}
        self.assertRedirects(self.client.post(url, payload), base)
        self.assertContains(self.client.get(base + "?connection=draft"), "RunPod")
        payload["approved"] = "on"
        self.assertContains(self.client.post(url, payload), "Добавьте ссылку")
        payload.update(proof=self.p.site, checked=now().date().isoformat())
        self.assertRedirects(self.client.post(url, payload), base)
        self.assertRedirects(
            self.client.get("/go/runpod"), payload["target"], fetch_redirect_response=False
        )
        for i, (state, currency, value) in enumerate(
            [
                ("approved", "USD", 10),
                ("pending", "USD", 99),
                ("approved", "EUR", 4),
                ("approved", "USD", 3),
            ]
        ):
            m.Conversion.objects.create(
                provider=self.p, state=state, currency=currency, amount=value, reference=str(i)
            )
        result = self.client.get(base + "?connection=live")
        self.assertContains(result, "13 USD")
        self.assertContains(result, "4 EUR")
        self.assertNotContains(result, "99 USD")
        self.assertEqual(result.context["cl"].result_list[0].hits, 1)
        self.assertContains(self.client.get("/admin/"), "13 USD")
        self.assertContains(self.client.get(url), "Подключена")

    def test_affiliate_directory(self):
        from radar.integrations.partners import PartnerForm

        entries = m.Affiliate.objects.all()
        self.assertEqual(entries.exclude(signup="").count(), 10)
        self.assertFalse(entries.filter(approved=True).exists())
        for entry in entries:
            entry.full_clean()
        item = self.p.affiliate
        data = dict(
            provider=self.p.pk,
            target=item.signup,
            approved=True,
            program=item.program,
            signup=item.signup,
            payout=item.payout,
        )
        self.assertIn("target", PartnerForm(data, instance=item).errors)
        data["target"] = "https://cloud.vast.ai/?test=1"
        self.assertIn("target", PartnerForm(data, instance=item).errors)
        data["target"] = "https://console.runpod.io/?test=1"
        form = PartnerForm(data, instance=item)
        self.assertTrue(form.is_valid(), form.errors)
        saved = form.save()
        self.assertEqual(saved.proof, item.program)
        self.assertEqual(saved.checked, now().date())
        self.assertRedirects(
            self.client.get("/go/runpod"), data["target"], fetch_redirect_response=False
        )
