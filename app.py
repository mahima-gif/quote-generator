"""Flask backend for Quote Generator with History.

Request-response flow:
1. Browser loads GET / -> receives static/index.html and fetches GET /history.
2. User clicks "New quote" -> browser sends POST /quotes/new.
3. Flask fetches a quote from the external API (never from the browser), validates
   the payload, and attempts to insert it into SQLite via database.save_quote().
4. If the quote is a duplicate, Flask retries up to 3 total fetches before returning
   saved=False. Finally, Flask returns the quote, saved flag, and latest 10 rows.
"""

import logging
import os
from typing import Tuple

from flask import Flask, jsonify
import requests

import database


DEFAULT_QUOTE_API_URL = "https://dummyjson.com/quotes/random"
DEFAULT_QUOTE_API_TIMEOUT = 5.0
MAX_DUPLICATE_ATTEMPTS = 3
USER_AGENT = "QuoteGeneratorHistory/1.0"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)

app = Flask(__name__, static_folder="static", static_url_path="/static")
# Ensure the SQLite table exists as soon as the app starts.
database.init_db()


class QuoteServiceError(Exception):
    """Raised when the upstream quote service fails or returns invalid data."""

    def __init__(self, user_message: str, status_code: int = 502) -> None:
        super().__init__(user_message)
        self.user_message = user_message
        self.status_code = status_code


def get_api_config() -> Tuple[str, float]:
    """Read upstream quote API URL and timeout from environment variables."""
    url = os.environ.get("QUOTE_API_URL") or DEFAULT_QUOTE_API_URL
    raw_timeout = os.environ.get("QUOTE_API_TIMEOUT")
    try:
        timeout = float(raw_timeout) if raw_timeout else DEFAULT_QUOTE_API_TIMEOUT
        if timeout <= 0:
            timeout = DEFAULT_QUOTE_API_TIMEOUT
    except ValueError:
        timeout = DEFAULT_QUOTE_API_TIMEOUT
    return url, timeout


def fetch_quote_from_upstream() -> Tuple[str, str]:
    """Fetch and validate a single quote from the external quote API.

    Why this runs on the backend instead of in browser JavaScript:
    - Hides the upstream API URL/implementation details from the client.
    - Avoids browser CORS restrictions when calling third-party domains.
    - Lets the server validate the response and persist it in SQLite atomically.
    """
    url, timeout = get_api_config()

    try:
        # Always pass an explicit timeout so a slow or hung upstream server cannot
        # tie up a Flask worker thread indefinitely.
        response = requests.get(
            url,
            timeout=timeout,
            headers={"User-Agent": USER_AGENT},
        )
        response.raise_for_status()
        payload = response.json()
    except requests.exceptions.Timeout as exc:
        logger.warning("Upstream quote API timed out after %.2fs: %s", timeout, exc)
        raise QuoteServiceError(
            "The quote service took too long to respond. Please try again in a moment.",
            status_code=504,
        ) from exc
    except requests.exceptions.RequestException as exc:
        logger.warning("Upstream quote API request failed: %s", exc)
        raise QuoteServiceError(
            "We couldn't reach the quote service. Please try again in a moment.",
            status_code=502,
        ) from exc
    except ValueError as exc:
        logger.warning("Upstream quote API returned invalid JSON: %s", exc)
        raise QuoteServiceError(
            "The quote service returned an unexpected response. Please try again.",
            status_code=502,
        ) from exc

    try:
        if not isinstance(payload, dict):
            raise TypeError("Expected JSON object from upstream quote API")

        raw_quote = payload["quote"]
        raw_author = payload["author"]

        if not isinstance(raw_quote, str) or not isinstance(raw_author, str):
            raise TypeError("Expected 'quote' and 'author' to be strings")

        quote_text = raw_quote.strip()
        author_name = raw_author.strip()
        if not quote_text or not author_name:
            raise ValueError("Quote text or author is empty")
    except (KeyError, TypeError, ValueError) as exc:
        logger.warning("Upstream quote API payload validation failed: %s", exc)
        raise QuoteServiceError(
            "The quote service returned incomplete data. Please try again.",
            status_code=502,
        ) from exc

    return quote_text, author_name


@app.get("/")
def index():
    """Serve the single-page frontend."""
    return app.send_static_file("index.html")


@app.get("/history")
def get_history():
    """Return the last 10 saved quotes, newest first."""
    history = database.get_recent_history(limit=10)
    return jsonify({"history": history}), 200


@app.post("/quotes/new")
def create_new_quote():
    """Fetch a quote from the external API, save it if new, and return updated history."""
    last_quote = None
    saved = False

    # Try up to MAX_DUPLICATE_ATTEMPTS times to find a quote not yet in history.
    # The database UNIQUE(text, author) constraint is the source of truth for
    # duplicate detection; `saved` comes directly from cursor.rowcount.
    for _ in range(MAX_DUPLICATE_ATTEMPTS):
        try:
            text, author = fetch_quote_from_upstream()
        except QuoteServiceError as exc:
            return jsonify({"error": exc.user_message}), exc.status_code

        saved, last_quote = database.save_quote(text, author)
        if saved:
            break

    history = database.get_recent_history(limit=10)
    return jsonify({"quote": last_quote, "saved": saved, "history": history}), 200


@app.errorhandler(404)
def not_found(_error):
    """Return JSON instead of an HTML page for unknown routes."""
    return jsonify({"error": "The requested resource was not found."}), 404


@app.errorhandler(Exception)
def internal_error(error):
    """Catch unexpected exceptions and return a safe JSON 500 response."""
    logger.exception("Unhandled server error: %s", error)
    return jsonify({"error": "Something went wrong on the server. Please try again."}), 500


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "5000"))
    app.run(host="127.0.0.1", port=port)
