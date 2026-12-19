"""Tests for feed/db.py and the listener's handling of Jetstream messages.

Each test uses its own temporary database. Run with: .venv/bin/python -m pytest
"""

import json

import pytest

from feed import db
from feed.listener import handle_message


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "test.sqlite")
    yield c
    c.close()


def message(text, operation="create", rkey="3abc", langs=("en",), reply=False, time_us=1_766_000_000_000_000):
    """Build a Jetstream message shaped like the real ones."""
    commit = {"operation": operation, "collection": "app.bsky.feed.post", "rkey": rkey}
    if operation == "create":
        record = {"text": text, "langs": list(langs), "createdAt": "2026-12-18T01:00:00.000Z"}
        if reply:
            record["reply"] = {"root": {"uri": "at://did:plc:root/app.bsky.feed.post/1"},
                               "parent": {"uri": "at://did:plc:root/app.bsky.feed.post/1"}}
        commit["record"] = record
    return json.dumps({"did": "did:plc:example", "time_us": time_us, "kind": "commit", "commit": commit})


def rows(conn, sql):
    return conn.execute(sql).fetchall()


def test_matching_post_is_saved_with_its_matches(conn):
    handle_message(conn, message("Pistons up 10 at halftime"))
    assert rows(conn, "SELECT score, text, is_reply FROM posts") == [(4, "Pistons up 10 at halftime", 0)]
    assert sorted(rows(conn, "SELECT phrase, points FROM post_matches")) == [("halftime", 1), ("pistons", 3)]


def test_low_score_and_other_languages_are_not_saved(conn):
    handle_message(conn, message("Love Ron", rkey="a"))
    handle_message(conn, message("Pistons vencem", rkey="b", langs=("pt",)))
    assert rows(conn, "SELECT COUNT(*) FROM posts") == [(0,)]


def test_reply_root_is_kept(conn):
    handle_message(conn, message("Ausar block!", reply=True))
    assert rows(conn, "SELECT is_reply, reply_root FROM posts") == [(1, "at://did:plc:root/app.bsky.feed.post/1")]


def test_replayed_post_is_saved_once(conn):
    handle_message(conn, message("Pistons win"))
    handle_message(conn, message("Pistons win"))  # same post again after a reconnect
    assert rows(conn, "SELECT COUNT(*) FROM posts") == [(1,)]
    assert rows(conn, "SELECT COUNT(*) FROM post_matches") == [(1,)]


def test_delete_hides_post_and_drops_text(conn):
    handle_message(conn, message("Pistons win"))
    handle_message(conn, message(None, operation="delete"))
    (text, deleted_at), = rows(conn, "SELECT text, deleted_at FROM posts")
    assert text is None and deleted_at is not None


def test_delete_of_unknown_post_writes_nothing(conn):
    handle_message(conn, message(None, operation="delete", rkey="never-saved"))
    assert rows(conn, "SELECT COUNT(*) FROM posts") == [(0,)]


def test_edits_are_ignored(conn):
    handle_message(conn, message("Pistons win"))
    edit = json.loads(message("Pistons win big", operation="create"))
    edit["commit"]["operation"] = "update"
    handle_message(conn, json.dumps(edit))
    assert rows(conn, "SELECT text FROM posts") == [("Pistons win",)]


def test_handle_message_returns_cursor(conn):
    assert handle_message(conn, message("anything", time_us=123)) == 123


def test_state_round_trip(conn):
    assert db.get_state(conn, "cursor") is None
    db.set_state(conn, "cursor", "100")
    db.set_state(conn, "cursor", "200")
    assert db.get_state(conn, "cursor") == "200"


# --- Account tiers in the listener ------------------------------------------------------

def test_writer_posts_are_saved_whatever_they_score(conn):
    tiers = {"did:plc:example": "writer"}
    handle_message(conn, message("New article up, link below", rkey="a"), tiers)
    handle_message(conn, message("Notas del partido", rkey="b", langs=("es",)), tiers)
    assert sorted(rows(conn, "SELECT score, via_tier FROM posts")) == [(0, "writer"), (0, "writer")]


def test_gameday_and_gametime_tiers_are_not_active_yet(conn):
    for tier in ("gameday", "gametime"):
        handle_message(conn, message("New article up", rkey=tier), {"did:plc:example": tier})
    assert rows(conn, "SELECT COUNT(*) FROM posts") == [(0,)]


def test_posts_saved_on_words_have_no_tier(conn):
    handle_message(conn, message("Pistons win"), {"did:plc:someone-else": "writer"})
    assert rows(conn, "SELECT via_tier FROM posts") == [(None,)]


def test_old_database_gets_the_new_column(tmp_path):
    path = tmp_path / "old.sqlite"
    old = db.sqlite3.connect(path)
    old.execute("CREATE TABLE posts (uri TEXT PRIMARY KEY, author_did TEXT, created_at TEXT,"
                " seen_at TEXT, text TEXT, is_reply INTEGER, reply_root TEXT, langs TEXT,"
                " score INTEGER, game_id TEXT, deleted_at TEXT)")
    old.close()
    c = db.connect(path)
    assert "via_tier" in {row[1] for row in c.execute("PRAGMA table_info(posts)")}
    c.close()
