import os
from pathlib import Path

from playwright.sync_api import sync_playwright

SHOTS = Path(__file__).resolve().parents[1] / "local" / "screenshots"
SHOTS.mkdir(parents=True, exist_ok=True)

base = os.getenv("TEST_SITE", "http://127.0.0.1:8077")
with sync_playwright() as p:
    b = p.chromium.launch(channel=os.getenv("BROWSER", "chrome"))
    page = b.new_page()
    errors = []
    page.add_init_script("""window.metrics={lcp:0,cls:0}
        new PerformanceObserver(l=>{for(const e of l.getEntries())metrics.lcp=e.startTime}).observe({type:'largest-contentful-paint',buffered:true})
        new PerformanceObserver(l=>{for(const e of l.getEntries())if(!e.hadRecentInput)metrics.cls+=e.value}).observe({type:'layout-shift',buffered:true})""")
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("response", lambda r: errors.append((r.status, r.url)) if r.status >= 400 else None)
    for w in (1440, 360, 768, 1280):
        page.set_viewport_size({"width": w, "height": 960})
        for path in (
            "/ru",
            "/en/offers",
            "/ru/tools/gpu-advisor",
            "/ru/tools/rental-calculator",
            "/en/gpu",
            "/ru/models",
            "/ru/providers",
        ):
            page.goto(base + path)
            if path == "/ru":
                assert page.locator(".robot").is_visible()
                page.wait_for_timeout(400)
                page.screenshot(path=SHOTS / f"home{w}.png")
                print(w, page.evaluate("metrics"))
                page.keyboard.press("Tab")
                assert page.evaluate("document.activeElement.className==='brand'")
                page.click("#theme")
                page.wait_for_timeout(180)
                page.screenshot(path=SHOTS / f"day{w}.png")
                page.click("#theme")
                page.evaluate("document.activeElement.blur()")
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth"), (path, w)
    page.goto(base + "/ru")
    page.emulate_media(reduced_motion="no-preference")

    def city_frame():
        return page.locator("#landscape canvas").nth(1).evaluate("el=>el.toDataURL()")

    frame = city_frame()
    page.wait_for_timeout(600)
    assert city_frame() != frame
    page.evaluate("window.scrollTo(0,700)")
    page.wait_for_function("""() => {
        const [sky, far, near] = Array.from(document.querySelectorAll('#landscape canvas'), el => el.getBoundingClientRect().top)
        return near < far && far < sky && sky < 0
    }""")
    page.screenshot(path=SHOTS / "scroll.png")
    page.emulate_media(reduced_motion="reduce")
    page.wait_for_function(
        "() => [...document.querySelectorAll('#landscape canvas')].every(el => getComputedStyle(el).transform==='none')"
    )
    frame = city_frame()
    page.wait_for_timeout(600)
    assert city_frame() == frame
    page.emulate_media(reduced_motion="no-preference")
    page.evaluate("window.scrollTo(0,0)")
    page.click(".task-choice[data-task=llm]")
    page.get_by_role("button", name="7B", exact=True).click()
    page.get_by_role("button", name="4 bit", exact=True).click()
    page.wait_for_selector("#thread a[href*='gpu-advisor']")
    assert "3.5 GB" in page.inner_text("#thread")
    page.click("#thread a[href*='gpu-advisor']")
    assert "/gpu-advisor?" in page.url
    page.goto(base + "/ru")
    assert "3.5 GB" in page.inner_text("#thread")
    page.click("#restart")
    page.click(".task-choice[data-task=image]")
    page.click("#thread a[href*='gpu-advisor']")
    assert page.input_value("[name=task]") == "image"
    page.goto(base + "/ru")
    page.click("#restart")
    assert page.locator("#nav a").all_text_contents() == ["Провайдеры", "Гайды"]
    page.click(".more-tools summary")
    page.click(".more-tools a[href$=offers]")
    assert page.url.endswith("/offers")
    page.goto(base + "/ru")
    page.click("#theme")
    page.wait_for_function("document.documentElement.dataset.theme === 'light'")
    frame = city_frame()
    page.wait_for_timeout(600)
    assert city_frame() == frame
    page.screenshot(path=SHOTS / "day.png", animations="disabled")
    page.set_viewport_size({"width": 360, "height": 850})
    page.screenshot(path=SHOTS / "day360short.png", animations="disabled")
    page.click("#menu")
    assert page.locator("#nav a[href$=providers]").is_visible()
    page.keyboard.press("Escape")
    page.click(".more-tools summary")
    assert page.locator(".more-tools a[href$=rental-calculator]").is_visible()
    assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
    page.click(".more-tools summary")
    page.fill("#composer textarea", "Хочу Llama 8B по 2 часа в день")
    page.click("#composer [type=submit]")
    page.get_by_role("button", name="4 bit", exact=True).click()
    page.wait_for_selector("#thread a[href*='gpu-advisor']")
    page.reload()
    assert "4.0 GB" in page.inner_text("#thread")
    page.fill("#composer textarea", "0.20 USD/ч")
    page.press("#composer textarea", "Enter")
    page.wait_for_selector("#thread a[href*='rental-calculator?']")
    assert "12.00 USD" in page.inner_text("#thread")
    assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
    page.screenshot(path=SHOTS / "dialogue.png", animations="disabled")
    page.click("#restart")
    assert page.locator("#starter").is_visible()
    page.set_viewport_size({"width": 1280, "height": 960})
    page.click(".prefs>a")
    assert page.locator("html").get_attribute("data-theme") == "light"
    assert page.url.endswith("/en")
    page.click(".more-tools summary")
    page.click(".more-tools a[href$=offers]")
    page.fill(".filters [name=q]", "Qwen")
    page.click(".filters button")
    page.click('a[href*="/models/qwen"]')
    page.click(".prose .primary")
    assert "KV-cache" in page.inner_text("#result")
    page.goto(base + "/ru/tools/rental-calculator")
    page.fill("[name=rate]", "0.2")
    page.fill("[name=count]", "2")
    page.click("form.card button")
    assert "48,00 USD" in page.inner_text("#result")
    page.select_option("[name=unit]", "instance-hour")
    page.click("form.card button")
    assert "24,00 USD" in page.inner_text("#result")
    page.goto(base + "/ru/tools/gpu-advisor?task=video")
    page.fill("[name=workflow]", "test")
    page.fill("[name=peak]", "12")
    page.click("[name=run]")
    assert "15 GB" in page.inner_text("#result")
    page.goto(base + "/admin/")
    assert page.locator("#id_password").count() == 1
    page.goto(base + "/ru/offers")
    page.fill("[name=vram]", "48")
    page.select_option("[name=kind]", "spot")
    page.click(".filters button")
    page.reload()
    assert page.input_value("[name=vram]") == "48" and page.input_value("[name=kind]") == "spot"
    page.goto(base + "/ru/tools/vram-calculator")
    page.click("[name=run]")
    assert "3,5 GB" in page.inner_text("#result")
    assert not errors, errors
    print("E2E OK")
    b.close()
