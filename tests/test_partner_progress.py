from unittest.mock import Mock, patch

from django.core.management import call_command
from django.test import TestCase

from radar.integrations import progress
from radar.management.commands import telegram_monitor as bot
from radar.models import Affiliate


class ProgressTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed")
        cls.item = Affiliate.objects.get(provider__slug="runpod")

    def test_goal(self):
        self.assertEqual(self.item.customer_goal, 25)
        self.assertIsNone(self.item.qualified)
        self.assertIn("Нет данных", progress.summary(self.item))
        self.assertFalse(
            Affiliate.objects.exclude(pk=self.item.pk).filter(customer_goal__isnull=False).exists()
        )
        for bad in ["-1", "1.5", "1e5", "1000000000", "N"]:
            self.assertIn("Формат", progress.update_count("/progress runpod " + bad))
        self.assertIn("Проверьте", progress.update_count("/progress vastai 25"))
        progress.update_count("/progress RunPod 0")
        self.item.refresh_from_db()
        self.assertIn("0 / 25", progress.bar(self.item))

    def test_crossing(self):
        send = Mock()
        progress.update_count("/progress runpod 24")
        progress.notify(send)
        send.assert_not_called()
        self.assertIn("Осталось 1", progress.overview())
        for n in (25, 25, 26):
            progress.update_count(f"/progress runpod {n}")
            progress.notify(send)
        send.assert_called_once()
        self.assertIn("25 / 25", send.call_args.args[1])
        progress.update_count("/progress runpod 23")
        progress.update_count("/progress runpod 28")
        progress.notify(send)
        self.assertEqual(send.call_count, 2)
        self.item.refresh_from_db()
        self.item.cash_active = True
        self.item.save()
        progress.notify(send)
        self.assertEqual(send.call_count, 2)
        self.assertFalse(progress.ready().exists())

    def test_retry(self):
        send = Mock(side_effect=TimeoutError)
        progress.update_count("/progress runpod 25")
        with self.assertRaises(TimeoutError):
            progress.notify(send)
        self.item.refresh_from_db()
        self.assertIsNone(self.item.reminded_at)
        send.side_effect = None
        progress.notify(send)
        self.item.refresh_from_db()
        self.assertIsNotNone(self.item.reminded_at)

    @patch.object(bot, "api")
    def test_telegram(self, api):
        msg = {"from": {"id": 2}, "chat": {"type": "private", "id": 1}, "text": "/progress runpod 25"}
        bot.handle(1, {"message": msg})
        api.assert_not_called()
        self.assertFalse(progress.ready().exists())
        msg["from"]["id"] = 1
        bot.handle(1, {"message": msg})
        self.assertEqual(progress.ready().count(), 1)
        bot.partner_alerts(1)
        self.assertIn("RunPod", api.call_args.kwargs["text"])
        bot.reply(1, "/partners")
        self.assertIn("25 / 25", api.call_args.kwargs["text"])
        bot.reply(1, "partner:" + str(self.item.pk))
        self.assertIn("10 USD", api.call_args.kwargs["text"])
