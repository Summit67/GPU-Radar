"""Run with python manage.py test tests.admin_e2e (isolated test DB, Chrome)."""

import secrets
from pathlib import Path

from django.contrib.auth.models import User
from django.contrib.staticfiles.testing import StaticLiveServerTestCase
from django.core.management import call_command
from playwright.sync_api import sync_playwright

SHOTS = Path(__file__).resolve().parents[1] / "local" / "screenshots"
SHOTS.mkdir(parents=True, exist_ok=True)


class PanelBrowser(StaticLiveServerTestCase):
    def test_navigation(self):
        call_command("seed")
        password = secrets.token_urlsafe()
        User.objects.create_superuser(username="demo", password=password)
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="chrome")
            page = browser.new_page(viewport={"width": 1366, "height": 920})
            page.set_default_timeout(6000)
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(self.live_server_url + "/admin/")
            page.fill("#id_username", "demo")
            page.fill("#id_password", password)
            page.click('[type="submit"]')
            page.wait_for_selector(".cta")
            page.screenshot(path=SHOTS / "panel.png")
            page.click(".cta")
            page.wait_for_selector("#result_list")
            page.screenshot(path=SHOTS / "partners.png")
            page.locator("#result_list").get_by_text("RunPod", exact=True).click()
            page.wait_for_selector("#id_target")
            page.screenshot(path=SHOTS / "partnerform.png")
            self.assertIn("12%", page.inner_text(".terms-grid"))
            edit_url = page.url
            page.fill("#id_target", "https://console.runpod.io/?test=1")
            self.assertEqual(page.input_value("#id_customer_goal"), "25")
            page.fill("#id_qualified", "24")
            page.check("#id_approved")
            page.click('[name="_save"]')
            page.wait_for_selector(".status.live")
            self.assertIn("24 / 25", page.inner_text("#result_list"))
            page.goto(edit_url)
            self.assertIn("Осталось 1", page.inner_text(".partner-meter"))
            self.assertIn("Подключена", page.inner_text(".focus"))
            self.assertIn("12%", page.inner_text(".terms-grid"))
            for path in [
                page.url,
                self.live_server_url + "/admin/radar/affiliate/",
                self.live_server_url + "/admin/",
                self.live_server_url + "/admin/assistant/",
            ]:
                page.set_viewport_size({"width": 375, "height": 844})
                page.goto(path)
                print(path, page.evaluate("document.documentElement.scrollWidth"))
                page.screenshot(path=SHOTS / f"mobile{path.split('/')[-2]}.png")
                self.assertTrue(page.evaluate("document.documentElement.scrollWidth<=innerWidth"))
            page.check('[name="ai_chat"]')
            page.click('[name="action"][value="save_chat"]')
            self.assertTrue(page.is_checked('[name="ai_chat"]'))
            page.set_viewport_size({"width": 1280, "height": 960})
            page.goto(self.live_server_url + "/admin/assistant/")
            page.screenshot(path=SHOTS / "assistant-preview.png")
            page.set_viewport_size({"width": 375, "height": 844})
            page.goto(self.live_server_url + "/ru")
            self.assertEqual(page.locator("#composer input[type=checkbox]").count(), 0)
            self.assertTrue(page.evaluate("document.documentElement.scrollWidth<=innerWidth"))
            page.set_viewport_size({"width": 1280, "height": 960})
            page.wait_for_timeout(400)
            page.screenshot(path=SHOTS / "home-admin-ai.png")
            self.assertFalse(errors, errors)
            browser.close()
