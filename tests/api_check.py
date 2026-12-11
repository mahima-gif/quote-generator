"""Automated API & persistence verification script for Quote Generator with History.

Uses only the Python standard library + requests. Does not require internet access.
"""

import os
import socket
import subprocess
import sys
import tempfile
import time
from typing import Dict, List

import requests

# Allow importing tests/fake_quote_api.py regardless of current working directory.
TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
PROJECT_ROOT = os.path.dirname(TESTS_DIR)
if TESTS_DIR not in sys.path:
    sys.path.insert(0, TESTS_DIR)

from fake_quote_api import FakeQuoteAPIServer  # noqa: E402


def find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def start_flask_app(port: int, api_url: str, db_path: str, timeout_sec: str = "1") -> subprocess.Popen:
    env = os.environ.copy()
    env["PORT"] = str(port)
    env["QUOTE_API_URL"] = api_url
    env["QUOTE_API_TIMEOUT"] = timeout_sec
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
            resp = requests.get(f"{base_url}/history", timeout=1)
            if resp.status_code == 200:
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


def run_checks() -> int:
    results: List[Dict[str, str]] = []

    def record(name: str, passed: bool, detail: str = "") -> None:
        status = "PASS" if passed else "FAIL"
        results.append({"name": name, "status": status, "detail": detail})
        suffix = f" - {detail}" if detail else ""
        print(f"[{status}] {name}{suffix}")

    fake_api = FakeQuoteAPIServer().start()
    temp_dir = tempfile.TemporaryDirectory()
    db_path = os.path.join(temp_dir.name, "test_quotes.db")
    flask_port = find_free_port()
    base_url = f"http://127.0.0.1:{flask_port}"
    flask_proc = start_flask_app(flask_port, fake_api.url, db_path, timeout_sec="1")

    try:
        # 1. POST /quotes/new saves quote and appears in GET /history
        fake_api.set_mode("normal")
        r_new = requests.post(f"{base_url}/quotes/new", timeout=5)
        data_new = r_new.json()
        r_hist = requests.get(f"{base_url}/history", timeout=5)
        data_hist = r_hist.json()
        ok_new = (
            r_new.status_code == 200
            and data_new.get("saved") is True
            and isinstance(data_new.get("quote", {}).get("text"), str)
            and isinstance(data_new.get("quote", {}).get("author"), str)
            and str(data_new.get("quote", {}).get("fetched_at", "")).endswith("Z")
            and len(data_hist.get("history", [])) == 1
            and data_hist["history"][0]["text"] == data_new["quote"]["text"]
        )
        record("POST /quotes/new saves quote and updates GET /history", ok_new)

        # 2. Duplicate handling in repeat mode
        fake_api.set_mode("repeat")
        r_dup1 = requests.post(f"{base_url}/quotes/new", timeout=5)
        count_before = len(requests.get(f"{base_url}/history", timeout=5).json()["history"])
        r_dup2 = requests.post(f"{base_url}/quotes/new", timeout=5)
        data_dup2 = r_dup2.json()
        count_after = len(requests.get(f"{base_url}/history", timeout=5).json()["history"])
        ok_dup = (
            r_dup1.status_code == 200
            and r_dup2.status_code == 200
            and data_dup2.get("saved") is False
            and count_before == count_after
        )
        record("Duplicate quote in repeat mode returns saved=false without adding row", ok_dup)

        # 3. History limit: after 12 distinct quotes, GET /history returns 10 newest first
        fake_api.set_mode("normal")
        created_texts: List[str] = []
        for _ in range(12):
            resp = requests.post(f"{base_url}/quotes/new", timeout=5)
            if resp.status_code == 200 and resp.json().get("saved"):
                created_texts.append(resp.json()["quote"]["text"])

        hist_10 = requests.get(f"{base_url}/history", timeout=5).json()["history"]
        ids = [item["id"] for item in hist_10]
        ok_limit = (
            len(hist_10) == 10
            and ids == sorted(ids, reverse=True)
            and hist_10[0]["text"] == created_texts[-1]
        )
        record("History limit returns 10 items newest first after >10 distinct quotes", ok_limit)

        # 4. API failure modes: http500, timeout, badjson, missingfields, wrongtypes
        count_before_failures = len(requests.get(f"{base_url}/history", timeout=5).json()["history"])
        for mode in ("http500", "timeout", "badjson", "missingfields", "wrongtypes"):
            fake_api.set_mode(mode, timeout_seconds=2.5)
            resp = requests.post(f"{base_url}/quotes/new", timeout=5)
            content_type = resp.headers.get("Content-Type", "")
            body_text = resp.text
            is_json = "application/json" in content_type
            parsed = resp.json() if is_json else {}
            expected_status = 504 if mode == "timeout" else 502
            ok_mode = (
                resp.status_code == expected_status
                and is_json
                and isinstance(parsed.get("error"), str)
                and len(parsed["error"]) > 0
                and "Traceback" not in body_text
                and "<html" not in body_text.lower()
            )
            record(f"Failure mode '{mode}' returns friendly JSON {expected_status}", ok_mode)

        count_after_failures = len(requests.get(f"{base_url}/history", timeout=5).json()["history"])
        record(
            "Failure modes do not save any rows to history",
            count_before_failures == count_after_failures,
        )

        # 5. App remains healthy after failures
        r_index = requests.get(f"{base_url}/", timeout=5)
        r_hist_ok = requests.get(f"{base_url}/history", timeout=5)
        fake_api.set_mode("normal")
        r_recover = requests.post(f"{base_url}/quotes/new", timeout=5)
        ok_recover = (
            r_index.status_code == 200
            and r_hist_ok.status_code == 200
            and r_recover.status_code == 200
        )
        record("App stays healthy after failures and recovers on next normal request", ok_recover)

        # 6. Persistence across server restart with same QUOTE_DB
        history_before_restart = requests.get(f"{base_url}/history", timeout=5).json()["history"]
        stop_flask_app(flask_proc)

        flask_port_2 = find_free_port()
        base_url_2 = f"http://127.0.0.1:{flask_port_2}"
        flask_proc = start_flask_app(flask_port_2, fake_api.url, db_path, timeout_sec="1")
        history_after_restart = requests.get(f"{base_url_2}/history", timeout=5).json()["history"]
        record(
            "History persists identically across Flask restart with same QUOTE_DB",
            history_before_restart == history_after_restart,
        )

        # 7. Unknown route returns JSON 404
        r_404 = requests.get(f"{base_url_2}/nonexistent-route", timeout=5)
        ok_404 = (
            r_404.status_code == 404
            and "application/json" in r_404.headers.get("Content-Type", "")
            and isinstance(r_404.json().get("error"), str)
        )
        record("Unknown route returns JSON 404", ok_404)

    finally:
        stop_flask_app(flask_proc)
        fake_api.stop()
        temp_dir.cleanup()

    passed_count = sum(1 for item in results if item["status"] == "PASS")
    failed_count = len(results) - passed_count
    print(f"\nSummary: {passed_count}/{len(results)} passed, {failed_count} failed.")
    return 0 if failed_count == 0 else 1


if __name__ == "__main__":
    sys.exit(run_checks())
