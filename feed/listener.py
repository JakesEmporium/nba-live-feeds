"""Listener: read new Bluesky posts from Jetstream and save the NBA ones.

Jetstream is a public stream of everything happening on Bluesky, sent as JSON over a
websocket. We ask it for posts only (the `app.bsky.feed.post` collection), so each
message is one post being created, edited or deleted.

For each new English (or untagged) post, feed/scoring.py adds up its points for every
team (its text, link card and image alt text together); posts reaching the threshold for
any team are saved to SQLite (feed/db.py) with the teams and phrases that matched.
Posts by accounts in an active tier for a team (see feed/tiers.py) are saved whatever
they score or whatever language they're in, marked with via_tier for that team. For now
the writer and team tiers are active; the gameday and gametime tiers switch on with the
game windows in step 4b part 2.
When an author deletes a saved post, its text is removed and it's marked deleted.
Edits are ignored, so a saved post keeps its original text.

The listener remembers how far it has read (Jetstream's "cursor", a timestamp) and saves
it about once a minute. If the connection drops it reconnects, resuming a few seconds
before the saved cursor so nothing is missed; posts it already has are skipped.

Run it from the repo root:

    .venv/bin/python -m feed.listener

Stop it with Ctrl+C. Set FEED_DB to choose the database file (default data/feed.sqlite).
"""

import json
import logging
import os
import signal
import sqlite3
import time
from datetime import datetime, timezone

from websockets.exceptions import ConnectionClosed
from websockets.sync.client import connect as ws_connect

from feed import db
from feed.scoring import THRESHOLD, post_text, score, wanted_language

log = logging.getLogger("listener")

# Which Jetstream server to read from. Bluesky runs a few public ones; set the
# JETSTREAM_URL environment variable to use a different one without editing code.
JETSTREAM_URL = os.environ.get(
    "JETSTREAM_URL", "wss://jetstream2.us-east.bsky.network/subscribe"
)

# Only send us posts, not likes, follows, reposts and so on.
WANTED_COLLECTION = "app.bsky.feed.post"

CURSOR_SAVE_SECONDS = 60          # how often to save the cursor
RESUME_REWIND_US = 5 * 1_000_000  # resume this far (microseconds) before the saved cursor
MAX_RETRY_WAIT = 60               # longest wait between reconnect attempts, in seconds
TIER_RELOAD_SECONDS = 600         # how often to re-read account tiers from the database


def tier_active(tier: str | None) -> bool:
    """Whether an account in this tier is auto-in right now.

    Writers and team accounts always are. Gameday and gametime accounts will be during
    their game windows once the schedule arrives in step 4b part 2; until then they're
    stored but not used.
    """
    return tier in ("writer", "team")


def post_uri(did: str, rkey: str) -> str:
    """Build a post's permanent address (its AT URI) from the author's ID and record key.

    This address is what the feed server will hand back to Bluesky later.
    """
    return f"at://{did}/{WANTED_COLLECTION}/{rkey}"


def iso_from_us(time_us: int) -> str:
    """Jetstream timestamps are microseconds since 1970; turn one into UTC ISO 8601."""
    return datetime.fromtimestamp(time_us / 1_000_000, tz=timezone.utc).isoformat()


def handle_message(conn: sqlite3.Connection, raw: str,
                   tiers: dict[str, dict[str, str]] | None = None) -> int | None:
    """Act on one Jetstream message. Returns its timestamp (for the cursor), if any.

    `tiers` is {did: {team: tier}} from db.load_tiers.
    """
    event = json.loads(raw)
    time_us = event.get("time_us")

    # Jetstream also sends account and identity events; we only want commits.
    if event.get("kind") != "commit":
        return time_us

    commit = event["commit"]
    operation = commit.get("operation")
    uri = post_uri(event["did"], commit["rkey"])

    if operation == "delete":
        if db.mark_deleted(conn, uri, iso_from_us(time_us)):
            log.info("deleted by author: %s", uri)
        return time_us

    # "update" (an edit) is ignored on purpose; only new posts are scored.
    if operation != "create":
        return time_us

    record = commit.get("record", {})
    author_tiers = (tiers or {}).get(event["did"], {})
    via = {team: tier for team, tier in author_tiers.items() if tier_active(tier)}
    if not via and not wanted_language(record.get("langs")):
        return time_us

    text, extra = post_text(record)
    scores = score(text + "\n" + extra if extra else text)
    if not via and not any(s.points >= THRESHOLD for s in scores.values()):
        return time_us

    reply = record.get("reply")
    post = {
        "uri": uri,
        "author_did": event["did"],
        "created_at": record.get("createdAt", ""),
        "seen_at": iso_from_us(time_us),
        "text": text,
        "extra_text": extra or None,
        "is_reply": 1 if reply else 0,
        "reply_root": (reply or {}).get("root", {}).get("uri"),
        "langs": ",".join(record.get("langs") or []),
    }
    if db.save_post(conn, post, scores, via):
        teams = "; ".join(
            f"{team} {s.points} (" + ", ".join(f"{p} {pts}" for p, pts in s.matched.items()) + ")"
            for team, s in scores.items() if s.points >= THRESHOLD
        )
        via_text = " via " + ", ".join(f"{t} {tier}" for t, tier in via.items()) if via else ""
        log.info("saved %s%s: %s", teams or "-", via_text, text[:100].replace("\n", " / "))
    return time_us


def run(conn: sqlite3.Connection) -> None:
    """Read Jetstream forever, reconnecting with growing waits when the connection drops."""
    retry_wait = 1
    while True:
        saved = db.get_state(conn, "cursor")
        url = f"{JETSTREAM_URL}?wantedCollections={WANTED_COLLECTION}"
        if saved:
            url += f"&cursor={int(saved) - RESUME_REWIND_US}"
        cursor = int(saved) if saved else None
        last_save = time.monotonic()
        tiers, last_tier_load = db.load_tiers(conn), time.monotonic()
        try:
            log.info("connecting%s", f" (resuming from {iso_from_us(int(saved))})" if saved else "")
            with ws_connect(url, max_size=2**22, open_timeout=20) as websocket:
                log.info("connected; saving posts scoring %d+ for any team", THRESHOLD)
                for raw in websocket:
                    retry_wait = 1  # a message arrived, so the connection is healthy
                    if time.monotonic() - last_tier_load >= TIER_RELOAD_SECONDS:
                        tiers, last_tier_load = db.load_tiers(conn), time.monotonic()
                    cursor = handle_message(conn, raw, tiers) or cursor
                    if cursor and time.monotonic() - last_save >= CURSOR_SAVE_SECONDS:
                        db.set_state(conn, "cursor", str(cursor))
                        last_save = time.monotonic()
        except (ConnectionClosed, OSError, TimeoutError) as exc:
            if cursor:
                db.set_state(conn, "cursor", str(cursor))
            log.warning("connection lost (%s); retrying in %ds", exc.__class__.__name__, retry_wait)
            time.sleep(retry_wait)
            retry_wait = min(retry_wait * 2, MAX_RETRY_WAIT)
        except KeyboardInterrupt:
            if cursor:
                db.set_state(conn, "cursor", str(cursor))
            raise


def stop_on_terminate(signum, frame):
    # systemd stops services with SIGTERM; treat it like Ctrl+C so the cursor is saved.
    raise KeyboardInterrupt


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    signal.signal(signal.SIGTERM, stop_on_terminate)
    conn = db.connect()
    log.info("database: %s", db.DEFAULT_DB)
    try:
        run(conn)
    except KeyboardInterrupt:
        log.info("stopped")
    finally:
        conn.close()


if __name__ == "__main__":
    main()
