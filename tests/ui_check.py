"""Playwright UI verification script for Quote Generator with History.

Runs against the local Flask app and FakeQuoteAPIServer using a temporary
SQLite database, and captures screenshots for visual inspection and README.
"""

import os
import socket
import subprocess
import sys
import tempfile
import time
from typing import Dict, List

from playwright.sync_api import sync_playwright
import requests

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(TESTS_DIR)
SCREENSHOTS_DIR = os.path.join(PROJECT_ROOT, "screenshots")

if TESTS_DIR not in sys.path:
    sys.path.insert(0, TESTS_DIR)

from fake_quote_api import FakeQuoteAPIServer  # noqa: E402


def find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def start_flask_app(port: int, api_url: str, db_path: str) -> subprocess.Popen:
    env = os.environ.copy()
    env["PORT"] = str(port)
    env["QUOTE_API_URL"] = api_url
    env["QUOTE_API_TIMEOUT"] = "2"
    env["QUOTE_DB"] = db_path
    env["PYTHONUNBUFFERED"] = "1"

    proc = subprocess.Popen(
        [sys.executable, os.path.join(PROJECT_ROOT, "app.py")],
        cwd=PROJECT_ROOT,
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.STDOUT,
    )

    base_url = f"http://127.0.0.1:{port}"
    deadline = time.time() + 10.0
    while time.time() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f"Flask process exited prematurely with code {proc.returncode}")
        try:
            if requests.get(f"{base_url}/history", timeout=1).status_code == 200:
                return proc
        except requests.RequestException:
            time.sleep(0.15)

    proc.terminate()
    raise RuntimeError("Timed out waiting for Flask server to start")


def stop_flask_app(proc: subprocess.Popen) -> None:
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)


def run_ui_checks() -> int:
    os.makedirs(SCREENSHOTS_DIR, exist_ok=True)
    results: List[Dict[str, str]] = []

    def record(name: str, passed: bool, detail: str = "") -> None:
        status = "PASS" if passed else "FAIL"
        results.append({"name": name, "status": status, "detail": detail})
        suffix = f" - {detail}" if detail else ""
        print(f"[{status}] {name}{suffix}")

    fake_api = FakeQuoteAPIServer().start()
    temp_dir = tempfile.TemporaryDirectory()
    db_path = os.path.join(temp_dir.name, "ui_test_quotes.db")
    flask_port = find_free_port()
    base_url = f"http://127.0.0.1:{flask_port}"
    flask_proc = start_flask_app(flask_port, fake_api.url, db_path)

    page_errors: List[str] = []
    console_errors: List[str] = []

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(viewport={"width": 1280, "height": 840})
            page = context.new_page()

            page.on("pageerror", lambda err: page_errors.append(str(err)))
            page.on(
                "console",
                lambda msg: console_errors.append(msg.text)
                if msg.type == "error"
                else None,
            )

            # 1. Skeletons appear while /history loads, then empty state on fresh DB
            def delay_history(route):
                time.sleep(0.25)
                route.continue_()

            page.route("**/history", delay_history)
            page.goto(base_url, wait_until="commit")
            page.locator("#history-skeleton").wait_for(state="visible", timeout=3000)
            skeleton_visible = page.locator("#history-skeleton").is_visible()
            page.locator("#history-empty").wait_for(state="visible", timeout=5000)
            empty_text = page.locator("#history-empty").inner_text().strip()
            page.unroute("**/history")
            record(
                "Skeletons appear while loading, then empty state on fresh database",
                skeleton_visible and "No quotes yet. Generate your first one." in empty_text,
            )

            # 2. Button disabled with spinner during request, re-enabled after, quote + status + history shown
            fake_api.set_mode("normal")

            def delay_new_quote(route):
                time.sleep(0.3)
                route.continue_()

            page.route("**/quotes/new", delay_new_quote)
            new_btn = page.locator("#new-quote-btn")
            new_btn.click()

            # Check in-flight loading state
            btn_disabled_during = new_btn.is_disabled()
            spinner_visible_during = page.locator("#btn-spinner").is_visible()
            label_during = page.locator("#new-quote-label").inner_text().strip()

            page.locator("#quote-display").wait_for(state="visible", timeout=5000)
            page.unroute("**/quotes/new")

            btn_enabled_after = not new_btn.is_disabled()
            status_saved = page.locator("#quote-status").inner_text().strip()
            hist_count_1 = page.locator(".history-item").count()
            record(
                "New quote button shows disabled+spinner while fetching and re-enables",
                btn_disabled_during and spinner_visible_during and label_during == "Fetching..." and btn_enabled_after,
            )
            record(
                "Clicking New quote shows featured quote, 'Saved to history', and history item",
                status_saved == "Saved to history" and hist_count_1 == 1,
            )

            # 3. Repeat mode shows 'Already in your history' and history does not grow
            fake_api.set_mode("repeat")
            new_btn.click()
            page.wait_for_function(
                "document.getElementById('quote-status').textContent.includes('Already in your history')",
                timeout=5000,
            )
            hist_count_after_dup = page.locator(".history-item").count()
            record(
                "Repeat mode shows 'Already in your history' without growing history",
                hist_count_after_dup == hist_count_1,
            )

            # Generate a few more distinct quotes for a rich desktop screenshot
            fake_api.set_mode("normal")
            for _ in range(4):
                new_btn.click()
                page.wait_for_function(
                    "document.getElementById('new-quote-btn').disabled === false",
                    timeout=5000,
                )
            page.wait_for_timeout(250)
            page.screenshot(path=os.path.join(SCREENSHOTS_DIR, "home.png"), full_page=False)

            # 4. Failure mode: inline notice + toast, previous quote & history preserved, Try again recovers
            prev_quote_text = page.locator("#featured-quote").inner_text()
            prev_hist_count = page.locator(".history-item").count()
            fake_api.set_mode("http500")
            new_btn.click()
            page.locator("#inline-error").wait_for(state="visible", timeout=5000)
            inline_err_text = page.locator("#inline-error-text").inner_text().strip()
            toast_text = page.locator("#toast-region .toast").first.inner_text().strip()
            preserved_ok = (
                page.locator("#featured-quote").inner_text() == prev_quote_text
                and page.locator(".history-item").count() == prev_hist_count
            )
            page.wait_for_timeout(250)
            page.screenshot(path=os.path.join(SCREENSHOTS_DIR, "error-state.png"), full_page=False)

            fake_api.set_mode("normal")
            page.locator("#retry-btn").click()
            page.wait_for_function(
                "document.getElementById('new-quote-btn').disabled === false",
                timeout=5000,
            )
            page.locator("#inline-error").wait_for(state="hidden", timeout=5000)
            recovered_hist_count = page.locator(".history-item").count()
            record(
                "Failure shows toast and inline notice, preserves state, and Try again recovers",
                bool(inline_err_text) and bool(toast_text) and preserved_ok and recovered_hist_count > prev_hist_count,
            )

            # 5. XSS safety: <b>hi</b> and Tom & Jerry <3 rendered literally with no <b> elements
            fake_api.set_mode("xss")
            new_btn.click()
            page.wait_for_function(
                "document.getElementById('featured-quote').textContent === '<b>hi</b>'",
                timeout=5000,
            )
            featured_author_text = page.locator("#featured-author").inner_text()
            bold_tags_count = page.locator("#featured-quote b, .history-item-quote b").count()
            record(
                "Special/HTML characters render literally without creating <b> elements",
                "Tom & Jerry <3" in featured_author_text and bold_tags_count == 0,
            )

            # 6. Only last 10 history items displayed after >10 distinct quotes
            fake_api.set_mode("normal")
            for _ in range(8):
                new_btn.click()
                page.wait_for_function(
                    "document.getElementById('new-quote-btn').disabled === false",
                    timeout=5000,
                )
            hist_count_capped = page.locator(".history-item").count()
            record("Only the last 10 history items are displayed", hist_count_capped == 10)

            # 7. Reload persistence
            saved_texts_before = [
                el.inner_text() for el in page.locator(".history-item-quote").all()
            ]
            page.reload(wait_until="networkidle")
            saved_texts_after = [
                el.inner_text() for el in page.locator(".history-item-quote").all()
            ]
            record(
                "History remains identical after page reload",
                saved_texts_before == saved_texts_after and len(saved_texts_after) == 10,
            )

            # 8. Mobile 390px check: no horizontal overflow
            page.set_viewport_size({"width": 390, "height": 844})
            page.wait_for_timeout(200)
            overflow_ok = page.evaluate(
                "document.documentElement.scrollWidth <= window.innerWidth"
            )
            page.screenshot(path=os.path.join(SCREENSHOTS_DIR, "mobile.png"), full_page=False)
            record("No horizontal overflow at 390px mobile width", bool(overflow_ok))

            # 9. Dark mode colors apply
            page.set_viewport_size({"width": 1280, "height": 840})
            page.emulate_media(color_scheme="dark")
            page.wait_for_timeout(200)
            bg_color = page.evaluate("getComputedStyle(document.body).backgroundColor")
            page.screenshot(path=os.path.join(SCREENSHOTS_DIR, "dark-mode.png"), full_page=False)
            record(
                "Dark mode background color (#141413) applies",
                bg_color == "rgb(20, 20, 19)",
                f"computed={bg_color}",
            )

            # 10. No uncaught console/page errors
            # Note: HTTP 500/502 in step 4 causes Chromium to log "Failed to load resource: status of 502"
            # to console, so we specifically check page_errors (uncaught JS exceptions).
            record(
                "No uncaught JS page errors during entire session",
                len(page_errors) == 0,
                f"page_errors={page_errors}",
            )

            browser.close()
    finally:
        stop_flask_app(flask_proc)
        fake_api.stop()
        temp_dir.cleanup()

    passed_count = sum(1 for item in results if item["status"] == "PASS")
    failed_count = len(results) - passed_count
    print(f"\nSummary: {passed_count}/{len(results)} passed, {failed_count} failed.")
    return 0 if failed_count == 0 else 1


if __name__ == "__main__":
    sys.exit(run_ui_checks())
