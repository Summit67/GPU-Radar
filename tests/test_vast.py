import json
from decimal import Decimal
from unittest.mock import patch

from django.core.cache import cache
from django.core.management import call_command
from django.test import TestCase, override_settings

from radar.assistant.chat import reply
from radar.integrations import vast
from radar.models import Offer, Provider, Review


def sample(**fields):
    # Isolated response fixture, never loaded in the catalogue or production.
    return (
        dict(
            id=101,
            machine_id=11,
            num_gpus=1,
            gpu_name="RTX 4090",
            gpu_ram=24564,
            dph_total=Decimal("0.12345"),
            reliability=Decimal("0.99"),
            verification="verified",
            rentable=True,
            rented=False,
            is_bid=False,
            geolocation="Test",
        )
        | fields
    )


@override_settings(VAST_LIVE=True)
class Quotes(TestCase):
    @classmethod
    def setUpTestData(cls):
        call_command("seed", vast_only=True)

    def setUp(self):
        cache.clear()
        self.addCleanup(cache.clear)

    @patch.object(vast, "fetch")
    def test_matching(self, fetch):
        fetch.return_value = [
            sample(),
            sample(id=102),
            sample(machine_id=12, rented=True),
            sample(machine_id=13, verification="unverified"),
            sample(machine_id=14, gpu_name="RTX 3090"),
            sample(machine_id=15, num_gpus=2),
            sample(machine_id=16, reliability=0.55),
            sample(machine_id=17, gpu_ram=8192),
            sample(machine_id=18, dph_total="NaN"),
            sample(machine_id=19, is_bid=True),
            {},
            None,
        ]
        a = reply({"message": "RTX 4090 на 4 часа"})
        self.assertEqual(len(a["quotes"]), 1)
        self.assertEqual(a["quotes"][0]["total"], "0.49")
        self.assertIn("/go/vastai?from=/ru/chat", [x["url"] for x in a["links"]])
        self.assertEqual(fetch.call_args.args[0]["gpu_name"], {"in": ["RTX 4090"]})
        self.assertEqual(fetch.call_args.args[0]["type"], "ondemand")
        self.assertFalse(Offer.objects.exists())
        self.assertFalse(Review.objects.exists())
        b = reply({"message": "Обновить цены", "state": a["state"]})
        self.assertEqual(a["quotes"], b["quotes"])
        fetch.assert_called_once()

    @patch.object(vast, "fetch")
    def test_budget_and_count(self, fetch):
        fetch.return_value = [sample(num_gpus=2)]
        a = reply({"message": "2 GPU RTX 4090 4 часа бюджет 0.49 USD"})
        self.assertEqual(a["quotes"], [])
        b = reply({"message": "2 GPU RTX 4090 4 часа бюджет 0.50 USD"})
        self.assertEqual(b["quotes"][0]["total"], "0.49")
        self.assertEqual(fetch.call_args.args[0]["num_gpus"], {"eq": 2})

    @patch.object(vast, "fetch")
    def test_not_applicable(self, fetch):
        for text in (
            "RTX 4090 1 час 5 EUR бюджет 5 EUR",
            "RTX 4090 spot",
            "RTX 4090 по 1 USD/ч 3 часа",
        ):
            self.assertFalse(reply({"message": text})["quotes"])
        Provider.objects.update(status="disabled")
        self.assertFalse(reply({"message": "RTX 4090"})["quotes"])
        fetch.assert_not_called()

    @patch.object(vast, "fetch", side_effect=TimeoutError)
    def test_timeout(self, fetch):
        a = reply({"message": "RTX 4090"})
        self.assertFalse(a["quotes"])
        self.assertIn("временно", a["message"])

    @patch.object(vast, "HTTPSConnection")
    def test_search_only(self, conn):
        client = conn.return_value
        client.getresponse.return_value.status = 200
        client.getresponse.return_value.read.return_value = json.dumps(
            {"offers": [sample(dph_total=0.25, reliability=0.99)]}
        ).encode()
        a = reply({"message": "LLM 7B 4 bit 2 часа в день"})
        self.assertEqual(a["quotes"][0]["total"], "15.00")
        self.assertEqual(client.request.call_args.args[:2], ("POST", "/api/v0/bundles/"))
        self.assertNotIn("LLM", client.request.call_args.args[2])
        self.assertEqual(Provider.objects.filter(status="published").count(), 1)
