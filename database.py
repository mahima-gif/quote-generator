"""SQLite persistence layer for the Quote Generator history.

Each HTTP request opens its own SQLite connection and closes it before returning
so connections are never shared across threads or leaked on errors.
"""

from datetime import datetime, timezone
import os
import sqlite3
from typing import Dict, List, Optional, Tuple


DEFAULT_DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "quotes.db")


def get_db_path() -> str:
    """Return the configured SQLite database path from QUOTE_DB or the default."""
    return os.environ.get("QUOTE_DB") or DEFAULT_DB_PATH


def get_connection() -> sqlite3.Connection:
    """Open a new SQLite connection configured to return dictionary-like rows."""
    conn = sqlite3.connect(get_db_path())
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    """Create the history table if it does not already exist."""
    conn = get_connection()
    try:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                text TEXT NOT NULL,
                author TEXT NOT NULL,
                fetched_at TEXT NOT NULL,
                -- Enforcing uniqueness in SQLite guarantees duplicate protection
                -- even if two requests arrive at the exact same moment.
                UNIQUE(text, author)
            )
            """
        )
        conn.commit()
    finally:
        conn.close()


def utc_now_iso() -> str:
    """Return the current UTC timestamp formatted as ISO-8601 with a trailing Z."""
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def save_quote(text: str, author: str, fetched_at: Optional[str] = None) -> Tuple[bool, Dict[str, str]]:
    """Persist a quote to history unless the same (text, author) pair already exists.

    Returns (saved, quote_dict) where `saved` is True only when a new row was inserted.
    """
    clean_text = text.strip()
    clean_author = author.strip()
    timestamp = fetched_at or utc_now_iso()

    conn = get_connection()
    try:
        # INSERT OR IGNORE relies on the UNIQUE(text, author) constraint rather than
        # a separate SELECT-then-INSERT check, which prevents race conditions and
        # keeps deduplication enforced at the database layer.
        cursor = conn.execute(
            """
            INSERT OR IGNORE INTO history (text, author, fetched_at)
            VALUES (?, ?, ?)
            """,
            (clean_text, clean_author, timestamp),
        )
        conn.commit()
        # SQLite sets rowcount to 1 if a row was inserted and 0 if it was ignored.
        saved = cursor.rowcount == 1
    finally:
        conn.close()

    return saved, {
        "text": clean_text,
        "author": clean_author,
        "fetched_at": timestamp,
    }


def get_recent_history(limit: int = 10) -> List[Dict[str, object]]:
    """Return the most recent saved quotes, newest first."""
    conn = get_connection()
    try:
        rows = conn.execute(
            """
            SELECT id, text, author, fetched_at
            FROM history
            ORDER BY id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
    finally:
        conn.close()

    return [
        {
            "id": row["id"],
            "text": row["text"],
            "author": row["author"],
            "fetched_at": row["fetched_at"],
        }
        for row in rows
    ]
