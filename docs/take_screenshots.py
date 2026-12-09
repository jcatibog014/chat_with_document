r"""Take the README's pictures (docs/screenshots/).

Start the app first, in its own window (--debug: templates are read fresh, and Try the demo
has no hourly limit), and let it run:

    cd C:\Users\USER\Documents\Workspace\chat_with_document
    .venv\Scripts\flask --app page_turner run --debug --port 5018

Then, in a second window (Playwright isn't in requirements.txt: borrow another project's):

    cd C:\Users\USER\Documents\Workspace\chat_with_document
    ..\expense_tracker\.venv\Scripts\python docs\take_screenshots.py

Every picture is of a fresh demo (Try the demo), so it shows the sample library.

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
HANDBOOK = "Sinag Solar Staff Handbook"
# The sample chats (page_turner/demo_samples.py CHATS), by their first question.
VACATION = "How many vacation days do I get?"
RED_LIGHT = "What does a red light on the battery mean?"
DRESS_CODE = "What is the dress code for the Christmas party?"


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


def try_demo(page):
    go(page, "/login")
    page.click("button:has-text('Try the demo')")
    page.wait_for_load_state("networkidle")
    close_toasts(page)


def open_handbook(page):
    go(page, "/library")
    page.click(f".doc-card a:has-text('{HANDBOOK}')")
    page.wait_for_load_state("networkidle")


def open_chat(page, title):
    go(page, "/chats")
    page.click(f".chat-row a:has-text('{title}')")
    page.wait_for_load_state("networkidle")


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge")

        page = browser.new_page(viewport=DESKTOP, color_scheme="light")
        go(page, "/login")
        shot(page, "login")
        try_demo(page)
        go(page, "/home")
        shot(page, "home")
        go(page, "/library")
        shot(page, "library")
        open_handbook(page)
        shot(page, "document")
        page.click(".tabs a:has-text('Passages')")
        page.wait_for_load_state("networkidle")
        shot(page, "passages")
        go(page, "/library/index")
        shot(page, "search-index")
        # Find Passages: the example search, with the first passage's scores open; then a reranked one.
        go(page, "/search")
        page.locator("details.why summary").first.click()
        shot(page, "find-passages")
        go(page, "/search?q=When+is+the+Cebu+warehouse+opening%3F&rerank=1")
        page.locator("details.why summary").first.click()
        page.locator(".result").first.scroll_into_view_if_needed()
        page.evaluate("window.scrollBy(0, -120)")
        shot(page, "find-passages-reranked")
        # Chats: the list, a sample chat with its cited answer, one that abstains, and a new chat.
        go(page, "/chats")
        shot(page, "chats")
        open_chat(page, VACATION)
        shot(page, "chat")
        open_chat(page, DRESS_CODE)
        shot(page, "chat-abstain")
        go(page, "/chats/new")
        # "Only the ones I choose" opens the library's list under it; tick one so the picture shows it.
        page.fill("textarea[name=question]", "What does a red light on the battery mean?")
        page.check('input[name=scope][value=chosen]')
        page.check("label.check-line:has-text('SB-5 Home Battery User Manual') input")
        shot(page, "chat-new")
        go(page, "/documents/new")
        shot(page, "document-new")
        go(page, "/settings/usage")
        shot(page, "settings")
        # Collections, and a citation opened in the source viewer at its words.
        go(page, "/library/collections")
        shot(page, "collections")
        open_chat(page, VACATION)
        page.locator(".cite-n").first.click()
        page.wait_for_load_state("networkidle")
        shot(page, "source")
        # The Retrieval Lab: the example comparison and the indexes.
        go(page, "/lab/compare")
        shot(page, "lab-compare")
        go(page, "/lab/indexes")
        shot(page, "lab-indexes")
        # The Evaluation Suite: the sample test set, a run, one question of it, and two runs compared.
        go(page, "/lab/sets")
        page.click(".eval-set-card a")
        page.wait_for_load_state("networkidle")
        shot(page, "test-set")
        go(page, "/lab/runs")
        shot(page, "eval-runs")
        page.click(".eval-runs tbody tr:has-text('Search and answer') td a")
        page.wait_for_load_state("networkidle")
        shot(page, "eval-run")
        page.click(".eval-results a >> nth=1")
        page.wait_for_load_state("networkidle")
        shot(page, "eval-case")
        go(page, "/lab/runs/compare")
        shot(page, "eval-compare")
        # Sharing: the chat's Share and Export card, and the read-only page its link opens.
        open_chat(page, VACATION)
        page.locator("#share").scroll_into_view_if_needed()
        page.evaluate("window.scrollBy(0, 200)")
        shot(page, "share")
        go(page, page.locator("[data-share-open]").get_attribute("href").replace(BASE, ""))
        shot(page, "shared")
        page.close()

        dark = browser.new_page(viewport=DESKTOP, color_scheme="dark")
        try_demo(dark)
        go(dark, "/library")
        shot(dark, "library-dark")
        open_chat(dark, RED_LIGHT)
        shot(dark, "chat-dark")
        go(dark, "/lab/runs/compare")
        shot(dark, "eval-compare-dark")
        dark.close()

        phone = browser.new_page(viewport=PHONE, color_scheme="light", has_touch=True, is_mobile=True, device_scale_factor=2)
        try_demo(phone)
        go(phone, "/library")
        shot(phone, "phone-library")
        open_handbook(phone)
        shot(phone, "phone-document")
        go(phone, "/search")
        shot(phone, "phone-find-passages")
        open_chat(phone, VACATION)
        shot(phone, "phone-chat")
        go(phone, "/lab/runs/compare")
        page_y = phone.locator(".run-chart").bounding_box()["y"]
        phone.evaluate(f"window.scrollTo(0, {page_y - 84})")  # below the phone's top bar
        shot(phone, "phone-eval-compare")
        phone.close()
        browser.close()


if __name__ == "__main__":
    main()
