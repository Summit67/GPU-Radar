from datetime import datetime, timedelta
from decimal import Decimal
from unittest.mock import Mock, patch

from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import TestCase, override_settings
from django.utils.timezone import now

from radar.integrations.reports import MSK, daily, describe, report
from radar.integrations.reviews import decide, propose
from radar.integrations.services import ADAPTERS, sync
from radar.management.commands import telegram_monitor as bot
from radar.models import GPU, DailyReport, Deal, Offer, PriceHistory, Provider, Review


@override_settings(TELEGRAM_REVIEW=True)
class ReviewTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed")
        cls.p = Provider.objects.get(slug="runpod")
        cls.g = GPU.objects.first()
        cls.user = User.objects.create_superuser("owner")
        cls.params = dict(
            external_id="unit-test",
            gpu=cls.g,
            status="published",
            price=Decimal("1"),
            currency="USD",
            kind="on-demand",
            unit="gpu-hour",
            until=now() + timedelta(days=2),
            source=cls.p.site,
        )

    def offer(self):
        return Offer(provider=self.p, **self.params)

    def deal(self):
        return Deal(
            provider=self.p,
            slug="unit-test",
            name="Тест",
            title_en="Test",
            status="published",
            verified=True,
            source=self.p.site,
            expires=now() + timedelta(days=2),
        )

    def test_prices(self):
        o = self.offer()
        row = propose(o, "CSV")
        self.assertFalse(Offer.objects.exists())
        self.assertIn("Подтверждено", decide(row.pk, True))
        o = Offer.objects.get()
        o.price = Decimal("0.8")
        change = propose(o, "Админка")
        self.assertIn("-20.00%", describe(change))
        self.assertEqual(Offer.objects.get().price, 1)
        self.assertIn("Подтверждено", decide(change.pk, True))
        self.assertIn("закрыта", decide(change.pk, True))
        self.assertEqual(PriceHistory.objects.count(), 2)
        self.assertEqual(PriceHistory.objects.first().previous, 1)
        self.assertEqual(Offer.objects.get().price, Decimal(".8"))
        self.assertIn("снизились: 1", report(now().astimezone(MSK).date()))

    def test_deal(self):
        d = self.deal()
        row = propose(d, "Админка")
        self.assertFalse(Deal.objects.exists())
        self.assertIn("Подтверждено", decide(row.pk, True))
        d = Deal.objects.get()
        d.name = "Новое название"
        row = propose(d, "Админка")
        self.assertIn("Новое название", describe(row))
        self.assertIn("Отклонено", decide(row.pk, False))
        self.assertEqual(Deal.objects.get().name, "Тест")

    def test_version(self):
        o = self.offer()
        o.save()
        o.price = Decimal(2)
        first = propose(o, "CSV")
        o.price = Decimal(3)
        second = propose(o, "CSV")
        decide(first.pk, True)
        self.assertEqual(Offer.objects.get().price, 1)
        Offer.objects.update(price=4)
        decide(second.pk, True)
        self.assertEqual(Offer.objects.get().price, 4)
        self.assertEqual(Review.objects.filter(state="stale").count(), 2)

    def test_expiry(self):
        row = propose(self.deal(), "Админка")
        Review.objects.update(deadline=now() - timedelta(seconds=1))
        self.assertIn("истёк", decide(row.pk, True))
        self.assertFalse(Deal.objects.exists())

    def test_refresh(self):
        i = self.p.integration
        i.mode = "api"
        i.confirmed = True
        i.save()
        adapter = Mock()
        adapter.fetch_offers.return_value = [self.params]
        with patch.dict(ADAPTERS, {self.p.slug: adapter}):
            self.assertEqual(sync(i).result, "ok")
            self.assertFalse(Offer.objects.exists())
            row = Review.objects.get()
            adapter.fetch_offers.return_value = [dict(self.params, price=Decimal(3))]
            self.assertIn("изменился", decide(row.pk, True))
            self.assertFalse(Offer.objects.exists())
            new = Review.objects.get(state="pending")
            self.assertNotEqual(row.pk, new.pk)
            adapter.fetch_offers.side_effect = TimeoutError()
            decide(new.pk, True)
            self.assertFalse(Offer.objects.exists())
            adapter.fetch_offers.side_effect = None
            self.assertIn("Подтверждено", decide(new.pk, True))
            self.assertEqual(Offer.objects.get().price, 3)

    @patch.object(bot, "api")
    def test_owner_callback(self, api):
        row = propose(self.offer(), "CSV")
        event = {
            "callback_query": {
                "id": "x",
                "from": {"id": 2},
                "message": {"chat": {"type": "private", "id": 1}},
                "data": f"approve:{row.pk}",
            }
        }
        bot.handle(1, event)
        self.assertFalse(Offer.objects.exists())
        event["callback_query"]["from"]["id"] = 1
        event["callback_query"]["data"] = f"later:{row.pk}"
        bot.handle(1, event)
        self.assertFalse(Offer.objects.exists())
        event["callback_query"]["data"] = f"approve:{row.pk}"
        bot.handle(1, event)
        self.assertTrue(Offer.objects.exists())

    @patch("radar.integrations.reports.now")
    def test_daily(self, clock):
        send = Mock()
        clock.return_value = datetime(2026, 12, 1, 8, 59, tzinfo=MSK)
        daily(9, send)
        send.assert_not_called()
        clock.return_value = clock.return_value + timedelta(minutes=1)
        send.side_effect = TimeoutError()
        with self.assertRaises(TimeoutError):
            daily(9, send)
        self.assertFalse(DailyReport.objects.exists())
        send.side_effect = None
        daily(9, send)
        daily(9, send)
        self.assertEqual(send.call_count, 2)
        self.assertIn("30.11.2026", send.call_args.args[0])

    def test_admin(self):
        self.client.force_login(self.user)
        for obj in (self.deal(), self.offer()):
            link = f"/admin/radar/{obj._meta.model_name}/add/"
            form = self.client.get(link).context["adminform"].form
            data = {}
            for k in form.fields:
                v = getattr(obj, k)
                if isinstance(v, datetime):
                    data[k + "_0"] = v.strftime("%Y-%m-%d")
                    data[k + "_1"] = v.strftime("%H:%M:%S")
                elif v is not None and v is not False:
                    data[k] = getattr(v, "pk", v)
            response = self.client.post(link, data)
            if response.status_code == 200:
                self.fail(str(response.context["errors"]))
            self.assertEqual(response.status_code, 302)
            self.assertFalse(type(obj).objects.exists())
            self.assertTrue(Review.objects.filter(kind=obj._meta.model_name).exists())
        for page in ("pricehistory", "review", "dailyreport"):
            self.assertEqual(self.client.get(f"/admin/radar/{page}/").status_code, 200)

    @patch.object(bot.time, "sleep")
    @patch.object(bot, "api")
    def test_delivery(self, api, sleep):
        row = propose(self.deal(), "Админка")
        bot.dispatch(1, 9)
        bot.dispatch(1, 9)
        api.assert_called_once()
        buttons = api.call_args.kwargs["reply_markup"]["inline_keyboard"]
        self.assertEqual(buttons[1][0]["callback_data"], f"approve:{row.pk}")
        self.assertEqual(buttons[0][0]["url"], self.p.site)
        bot.reply(1, "/pending")
        bot.reply(1, "/test")
        bot.handle(
            1,
            {
                "callback_query": {
                    "id": "x",
                    "from": {"id": 1},
                    "message": {"chat": {"type": "private", "id": 1}},
                    "data": "demo:yes",
                }
            },
        )
        self.assertFalse(Deal.objects.exists())
        row.refresh_from_db()
        self.assertIsNotNone(row.notified)
        self.assertEqual(row.state, "pending")
