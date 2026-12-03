r"""Take the README's pictures (docs/screenshots/).

Start the app first, in its own window (--debug: templates are read fresh), and let it run:

    cd C:\Users\USER\Documents\Workspace\chat_with_document
    .venv\Scripts\flask --app footnote run --debug --port 5018

Then, in a second window (Playwright isn't in requirements.txt: borrow another project's):

    cd C:\Users\USER\Documents\Workspace\chat_with_document
    ..\expense_tracker\.venv\Scripts\python docs\take_screenshots.py

Until Try the demo exists (stage 2), the pictures use a local reader account, "Lia Reyes",
which this script makes on the first run (and logs in to after that).

tests/test_readme.py checks that the README shows each picture in docs/screenshots/, and nothing else.
"""
import sys
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:5018"
OUT = Path(__file__).parent / "screenshots"
DESKTOP = {"width": 1440, "height": 900}
PHONE = {"width": 390, "height": 844}
READER = {"username": "lia", "name": "Lia Reyes", "password": "practice-reader-1"}


def shot(page, name, full=False):
    time.sleep(0.4)
    page.screenshot(path=str(OUT / f"{name}.png"), full_page=full)
    print("saved", name)


def close_toasts(page):
    for close in page.locator("[data-toast-close]").all():
        if close.is_visible():
            close.click()


def go(page, path):
    page.goto(BASE + path)
    page.wait_for_load_state("networkidle")
    close_toasts(page)


def log_in(page):
    go(page, "/login")
    page.fill("input[name=username]", READER["username"])
    page.fill("input[name=password]", READER["password"])
    page.click("button:has-text('Log in')")
    page.wait_for_load_state("networkidle")
    if "/login" not in page.url:
        return
    go(page, "/signup")
    page.fill("input[name=username]", READER["username"])
    page.fill("input[name=name]", READER["name"])
    page.fill("input[name=password]", READER["password"])
    page.fill("input[name=confirm_password]", READER["password"])
    page.click("button:has-text('Make my account')")
    page.wait_for_load_state("networkidle")


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")

        page = browser.new_page(viewport=DESKTOP, color_scheme="light")
        go(page, "/login")
        shot(page, "login")
        log_in(page)
        go(page, "/home")
        shot(page, "home")
        go(page, "/settings/usage")
        shot(page, "settings")
        page.close()

        dark = browser.new_page(viewport=DESKTOP, color_scheme="dark")
        log_in(dark)
        go(dark, "/home")
        shot(dark, "home-dark")
        dark.close()

        phone = browser.new_page(viewport=PHONE, color_scheme="light", has_touch=True, is_mobile=True, device_scale_factor=2)
        log_in(phone)
        go(phone, "/home")
        shot(phone, "phone-home")
        phone.close()
        browser.close()


if __name__ == "__main__":
    main()
