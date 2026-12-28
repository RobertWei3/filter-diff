"""Offline Chromium check. Install playwright in a separate environment."""

import sys
from pathlib import Path

from playwright.sync_api import sync_playwright


def verify(folder):
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome")
        page = browser.new_page(offline=True)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on(
            "request",
            lambda r: errors.append(r.url) if not r.url.startswith("file:") else None,
        )
        page.goto((folder / "index.html").resolve().as_uri())
        assert page.locator("#list a").count() == 1432, errors
        assert page.evaluate("""() => rows.every(r=>data.inputs[r.input] && data.summaries[r.group] &&
           Object.keys(r.executions).every(k=> k==='plan' || data.runs[k.split('/')[0]]))""")
        assert page.evaluate(
            """() => new Set([...document.querySelectorAll('#list a')].map(a=>a.hash)).size===rows.length"""
        )
        for link in page.locator("header a").all():
            assert (folder / link.get_attribute("href")).is_file()
        page.screenshot(path=str(folder.parent / (folder.name + "-wide.png")))
        page.select_option("#status", "failed")
        assert page.locator("#list a").count() == 77, errors
        page.select_option("#backend", "chroma")
        assert page.locator("#list a").count() == 22
        page.locator("#list a").nth(1).click()
        page.wait_for_function("location.hash.length===21")
        case = page.locator("article h2").inner_text()
        page.reload()
        assert page.locator("article h2").inner_text() == case
        page.locator("#search").fill("no-such-case")
        assert page.locator("article h2").inner_text() == "No matching units", errors
        page.locator("#reset").click()
        page.locator("#history summary").click()
        page.locator("#history a").filter(has_text="14.0.2 passed").nth(1).click()
        page.wait_for_function(
            "document.querySelector('article h2').textContent==='in-empty-list'"
        )
        page.set_viewport_size({"width": 375, "height": 820})
        page.select_option("#status", "untested")
        assert page.locator("#list a").count() == 2
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
        page.screenshot(
            path=str(folder.parent / (folder.name + "-mobile.png")), full_page=True
        )
        page.evaluate("location.hash='bad-id'")
        page.wait_for_function(
            "document.querySelector('article h2').textContent==='Unknown unit'"
        )
        assert not errors, errors
        print(
            "All unit links, local downloads, filtering, details, refresh, release navigation, invalid hash and narrow layout verified offline."
        )
        browser.close()


if __name__ == "__main__":
    verify(Path(sys.argv[1]))
