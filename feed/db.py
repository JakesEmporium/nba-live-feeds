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
    _add_missing_columns(conn)
    return conn


def _add_missing_columns(conn: sqlite3.Connection) -> None:
    """Bring a database made by an older version up to date.

    CREATE TABLE IF NOT EXISTS doesn't add columns to a table that already exists, so
    columns added later are added here.
    """
    existing = {row[1] for row in conn.execute("PRAGMA table_info(posts)")}
    if "via_tier" not in existing:
        with conn:
            conn.execute("ALTER TABLE posts ADD COLUMN via_tier TEXT")


def save_post(conn: sqlite3.Connection, post: dict, matches: dict[str, int]) -> bool:
    """Save a matched post and its matched phrases. Returns False if it was already saved.

    `post` has the keys of the posts table (except deleted_at; via_tier is optional).
    """
    post = {"via_tier": None, **post}
    with conn:  # one transaction: the post and its matches are saved together
        cur = conn.execute(
            """
            INSERT OR IGNORE INTO posts
                (uri, author_did, created_at, seen_at, text, is_reply,
                 reply_root, langs, score, game_id, via_tier)
            VALUES
                (:uri, :author_did, :created_at, :seen_at, :text, :is_reply,
                 :reply_root, :langs, :score, :game_id, :via_tier)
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


# --- Accounts and tiers ---------------------------------------------------------------

def load_tiers(conn: sqlite3.Connection) -> dict[str, str]:
    """Return {did: tier} for every account that currently has a tier."""
    return dict(conn.execute("SELECT did, tier FROM accounts WHERE tier IS NOT NULL"))


def get_account(conn: sqlite3.Connection, did: str) -> dict | None:
    conn.row_factory = sqlite3.Row
    try:
        row = conn.execute("SELECT * FROM accounts WHERE did = ?", (did,)).fetchone()
    finally:
        conn.row_factory = None
    return dict(row) if row else None


def save_account(conn: sqlite3.Connection, account: dict) -> None:
    """Insert or update one account row (all columns of the accounts table)."""
    with conn:
        conn.execute(
            """
            INSERT INTO accounts
                (did, handle, tier, posts_30d, pistons_30d, share, last_post_at,
                 runs_below, found_via, checked_at)
            VALUES
                (:did, :handle, :tier, :posts_30d, :pistons_30d, :share, :last_post_at,
                 :runs_below, :found_via, :checked_at)
            ON CONFLICT (did) DO UPDATE SET
                handle = excluded.handle, tier = excluded.tier,
                posts_30d = excluded.posts_30d, pistons_30d = excluded.pistons_30d,
                share = excluded.share, last_post_at = excluded.last_post_at,
                runs_below = excluded.runs_below, checked_at = excluded.checked_at
            """,
            account,
        )


def log_tier_change(conn: sqlite3.Connection, change: dict) -> None:
    with conn:
        conn.execute(
            """
            INSERT INTO tier_changes
                (did, handle, old_tier, new_tier, share, pistons_30d, reason, changed_at)
            VALUES
                (:did, :handle, :old_tier, :new_tier, :share, :pistons_30d, :reason, :changed_at)
            """,
            change,
        )


def frequent_authors(conn: sqlite3.Connection, since: str, limit: int) -> list[str]:
    """Authors with the most saved posts since a date, who aren't in a tier yet."""
    rows = conn.execute(
        """
        SELECT p.author_did
        FROM posts AS p
        LEFT JOIN accounts AS a ON a.did = p.author_did
        WHERE p.seen_at >= ? AND p.via_tier IS NULL AND a.tier IS NULL
        GROUP BY p.author_did
        HAVING COUNT(*) >= 3
        ORDER BY COUNT(*) DESC
        LIMIT ?
        """,
        (since, limit),
    )
    return [row[0] for row in rows]
