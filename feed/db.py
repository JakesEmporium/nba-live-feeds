"""SQLite access for the feed. All SQL is written out here or in schema.sql.

Functions take an open connection, so tests can use a temporary database.
"""

import os
import sqlite3
from pathlib import Path

SCHEMA_PATH = Path(__file__).with_name("schema.sql")

# Where the database lives. Set FEED_DB to put it somewhere else (the Pi will).
DEFAULT_DB = Path(os.environ.get("FEED_DB", "data/feed.sqlite"))


class OldDatabaseError(RuntimeError):
    """The file was made by the Pistons-only version (before step 4b)."""


def connect(path: Path = DEFAULT_DB) -> sqlite3.Connection:
    """Open (creating if needed) the database and make sure the tables exist."""
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    _refuse_old_layout(conn, path)
    # WAL lets the feed server read while the listener writes.
    conn.execute("PRAGMA journal_mode = WAL")
    # If the other program is mid-write, wait up to 5 seconds instead of failing.
    conn.execute("PRAGMA busy_timeout = 5000")
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA_PATH.read_text())
    return conn


def _refuse_old_layout(conn: sqlite3.Connection, path: Path) -> None:
    """Stop with a clear message on a database from before step 4b.

    The layout was replaced, not migrated (README, decision 7): no real data existed yet.
    """
    posts = {row[1] for row in conn.execute("PRAGMA table_info(posts)")}
    accounts = {row[1] for row in conn.execute("PRAGMA table_info(accounts)")}
    if "score" in posts or "tier" in accounts:
        conn.close()
        raise OldDatabaseError(
            f"{path} uses the Pistons-only layout from before step 4b. Move it aside "
            "(or set FEED_DB to a new file) and start again; it isn't migrated."
        )


def save_post(conn: sqlite3.Connection, post: dict, scores: dict, via: dict[str, str]) -> bool:
    """Save a post, the teams it's about and its matched phrases.

    `post` has the keys of the posts table (except deleted_at). `scores` is
    {team: TeamScore} from scoring.score; `via` is {team: tier} for the teams whose
    tier let it in. Returns False if the post was already saved.
    """
    with conn:  # one transaction: the post, its teams and its matches are saved together
        cur = conn.execute(
            """
            INSERT OR IGNORE INTO posts
                (uri, author_did, created_at, seen_at, text, extra_text, is_reply,
                 reply_root, langs)
            VALUES
                (:uri, :author_did, :created_at, :seen_at, :text, :extra_text, :is_reply,
                 :reply_root, :langs)
            """,
            post,
        )
        if cur.rowcount == 0:
            return False  # already saved (e.g. replayed after a reconnect)
        uri = post["uri"]
        teams = sorted(set(scores) | set(via))
        conn.executemany(
            "INSERT INTO post_teams (uri, team, score, via_tier) VALUES (?, ?, ?, ?)",
            [(uri, t, scores[t].points if t in scores else 0, via.get(t)) for t in teams],
        )
        conn.executemany(
            "INSERT INTO post_matches (uri, team, phrase, points) VALUES (?, ?, ?, ?)",
            [(uri, team, phrase, points)
             for team, team_score in scores.items()
             for phrase, points in team_score.matched.items()],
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
            "UPDATE posts SET text = NULL, extra_text = NULL, deleted_at = ? WHERE uri = ?",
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

def load_tiers(conn: sqlite3.Connection) -> dict[str, dict[str, str]]:
    """Return {did: {team: tier}} for every account with a tier for at least one team."""
    tiers: dict[str, dict[str, str]] = {}
    for did, team, tier in conn.execute(
        "SELECT did, team, tier FROM account_tiers WHERE tier IS NOT NULL"
    ):
        tiers.setdefault(did, {})[team] = tier
    return tiers


def _rows(conn: sqlite3.Connection, sql: str, params) -> list[dict]:
    conn.row_factory = sqlite3.Row
    try:
        return [dict(row) for row in conn.execute(sql, params)]
    finally:
        conn.row_factory = None


def get_account(conn: sqlite3.Connection, did: str) -> dict | None:
    rows = _rows(conn, "SELECT * FROM accounts WHERE did = ?", (did,))
    return rows[0] if rows else None


def get_account_tiers(conn: sqlite3.Connection, did: str) -> dict[str, dict]:
    """{team: account_tiers row} for one account."""
    rows = _rows(conn, "SELECT * FROM account_tiers WHERE did = ?", (did,))
    return {row["team"]: row for row in rows}


def save_account(conn: sqlite3.Connection, account: dict) -> None:
    """Insert or update one account row (all columns of the accounts table)."""
    with conn:
        conn.execute(
            """
            INSERT INTO accounts
                (did, handle, posts_30d, last_post_at, found_via, checked_at)
            VALUES
                (:did, :handle, :posts_30d, :last_post_at, :found_via, :checked_at)
            ON CONFLICT (did) DO UPDATE SET
                handle = excluded.handle, posts_30d = excluded.posts_30d,
                last_post_at = excluded.last_post_at, checked_at = excluded.checked_at
            """,
            account,
        )


def save_account_tier(conn: sqlite3.Connection, row: dict) -> None:
    """Insert or update one account's tier for one team."""
    with conn:
        conn.execute(
            """
            INSERT INTO account_tiers
                (did, team, tier, team_posts_30d, share, runs_below)
            VALUES
                (:did, :team, :tier, :team_posts_30d, :share, :runs_below)
            ON CONFLICT (did, team) DO UPDATE SET
                tier = excluded.tier, team_posts_30d = excluded.team_posts_30d,
                share = excluded.share, runs_below = excluded.runs_below
            """,
            row,
        )


def log_tier_change(conn: sqlite3.Connection, change: dict) -> None:
    with conn:
        conn.execute(
            """
            INSERT INTO tier_changes
                (did, handle, team, old_tier, new_tier, share, team_posts_30d, reason,
                 changed_at)
            VALUES
                (:did, :handle, :team, :old_tier, :new_tier, :share, :team_posts_30d,
                 :reason, :changed_at)
            """,
            change,
        )


def frequent_authors(conn: sqlite3.Connection, since: str, limit: int) -> list[str]:
    """Authors with the most saved posts since a date, who aren't in any team's tier yet."""
    rows = conn.execute(
        """
        SELECT p.author_did
        FROM posts AS p
        WHERE p.seen_at >= ?
          AND NOT EXISTS (
              SELECT 1 FROM account_tiers AS t
              WHERE t.did = p.author_did AND t.tier IS NOT NULL
          )
        GROUP BY p.author_did
        HAVING COUNT(*) >= 3
        ORDER BY COUNT(*) DESC
        LIMIT ?
        """,
        (since, limit),
    )
    return [row[0] for row in rows]
