"""SQLite access for the feed. All SQL is written out here or in schema.sql.

Functions take an open connection, so tests can use a temporary database.
"""

import os
import sqlite3
from pathlib import Path

SCHEMA_PATH = Path(__file__).with_name("schema.sql")

# Where the database lives. Set FEED_DB to put it somewhere else (the Pi will).
DEFAULT_DB = Path(os.environ.get("FEED_DB", "data/feed.sqlite"))


def connect(path: Path = DEFAULT_DB) -> sqlite3.Connection:
    """Open (creating if needed) the database and make sure the tables exist."""
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    # WAL lets the feed server read while the listener writes.
    conn.execute("PRAGMA journal_mode = WAL")
    # If the other program is mid-write, wait up to 5 seconds instead of failing.
    conn.execute("PRAGMA busy_timeout = 5000")
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA_PATH.read_text())
    return conn


def save_post(conn: sqlite3.Connection, post: dict, matches: dict[str, int]) -> bool:
    """Save a matched post and its matched phrases. Returns False if it was already saved.

    `post` has the keys of the posts table (except deleted_at).
    """
    with conn:  # one transaction: the post and its matches are saved together
        cur = conn.execute(
            """
            INSERT OR IGNORE INTO posts
                (uri, author_did, created_at, seen_at, text, is_reply,
                 reply_root, langs, score, game_id)
            VALUES
                (:uri, :author_did, :created_at, :seen_at, :text, :is_reply,
                 :reply_root, :langs, :score, :game_id)
            """,
            post,
        )
        if cur.rowcount == 0:
            return False  # already saved (e.g. replayed after a reconnect)
        conn.executemany(
            "INSERT INTO post_matches (uri, phrase, points) VALUES (?, ?, ?)",
            [(post["uri"], phrase, points) for phrase, points in matches.items()],
        )
    return True


def mark_deleted(conn: sqlite3.Connection, uri: str, deleted_at: str) -> bool:
    """Handle an author deleting a post: hide it and drop its text. Returns True if we had it.

    Most deletes on Bluesky are for posts we never saved, so check first with a
    read; that avoids a write to the SD card for every delete in the stream.
    """
    row = conn.execute(
        "SELECT 1 FROM posts WHERE uri = ? AND deleted_at IS NULL", (uri,)
    ).fetchone()
    if row is None:
        return False
    with conn:
        conn.execute(
            "UPDATE posts SET text = NULL, deleted_at = ? WHERE uri = ?",
            (deleted_at, uri),
        )
    return True


def get_state(conn: sqlite3.Connection, key: str) -> str | None:
    row = conn.execute("SELECT value FROM state WHERE key = ?", (key,)).fetchone()
    return row[0] if row else None


def set_state(conn: sqlite3.Connection, key: str, value: str) -> None:
    with conn:
        conn.execute(
            """
            INSERT INTO state (key, value) VALUES (?, ?)
            ON CONFLICT (key) DO UPDATE SET value = excluded.value
            """,
            (key, value),
        )
