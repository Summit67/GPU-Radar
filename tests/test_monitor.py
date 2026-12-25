from unittest.mock import patch
from urllib.parse import urlparse

from django.contrib.auth.models import User
from django.core.management import call_command
from django.test import TestCase

from radar.integrations.sources import LABELS, SOURCES
from radar.management.commands import telegram_monitor as bot
from radar.models import Integration, Provider


class MonitorTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed")

    def test_sources(self):
        self.assertSetEqual(set(Provider.objects.values_list("name", flat=True)), set(SOURCES))
        for info in SOURCES.values():
            self.assertTrue(any(info.get(k) for k in LABELS) and info["note"])
            for k in LABELS:
                if info.get(k):
                    self.assertEqual(urlparse(info[k]).scheme, "https")
        self.client.force_login(User.objects.create_superuser("test"))
        index = "/admin/radar/integration/"
        view = self.client.get(index)
        self.assertEqual(view.status_code, 200)
        for obj in Integration.objects.all():
            detail = self.client.get(f"{index}{obj.pk}/change/")
            self.assertContains(detail, SOURCES[obj.provider.name]["note"], html=False)

    @patch.object(bot, "api")
    def test_private_only(self, api):
        for sender, chat, kind in [
            (2, 2, "private"),
            (2, 1, "private"),
            (1, 1, "group"),
            (1, 2, "private"),
        ]:
            msg = {"from": {"id": sender}, "chat": {"type": kind, "id": chat}, "text": "/status"}
            bot.handle(1, {"message": msg})
            bot.handle(
                1,
                {
                    "callback_query": {
                        "message": msg,
                        "from": {"id": sender},
                        "data": "/status",
                        "id": "x",
                    }
                },
            )
        api.assert_not_called()

    @patch.object(bot, "api")
    def test_owner(self, api):
        msg = {"from": {"id": 1}, "chat": {"type": "private", "id": 1}, "text": "/start secret"}
        bot.handle(1, {"message": msg})
        self.assertNotIn("secret", str(api.call_args))
        for action in ["/status", "/sources", *["source:" + n for n in SOURCES]]:
            bot.handle(
                1, {"callback_query": {"message": msg, "from": {"id": 1}, "data": action, "id": "x"}}
            )
            self.assertEqual(api.call_args.kwargs["chat_id"], 1)
            self.assertTrue(api.call_args.kwargs["reply_markup"]["inline_keyboard"])
            self.assertLessEqual(len(action.encode()), 64)

    @patch.object(bot, "api")
    def test_hidden_partners(self, api):
        hidden = Provider.objects.get(slug="runpod")
        Provider.objects.exclude(slug="vastai").update(status="disabled")
        for cmd in [
            "/partners",
            "/sources",
            "/status",
            "source:RunPod",
            f"partner:{hidden.affiliate.pk}",
        ]:
            bot.reply(1, cmd)
            self.assertNotIn("RunPod", str(api.call_args))
            if cmd in ["/partners", "/sources"]:
                self.assertIn("Vast.ai", str(api.call_args))
