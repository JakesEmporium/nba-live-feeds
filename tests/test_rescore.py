"""Tests for tools/rescore.py: comparing stored scores with re-scored ones. No network."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))

import rescore  # noqa: E402
from feed import db, scoring  # noqa: E402


def test_compare_finds_leavers_joiners_and_weak_posts(tmp_path):
    conn = db.connect(tmp_path / "feed.sqlite")
    def save(rkey, text, team, old, via=None):
        uri = f"at://did:plc:fan/app.bsky.feed.post/{rkey}"
        conn.execute("INSERT INTO posts (uri, author_did, created_at, seen_at, text, is_reply, langs) "
                     "VALUES (?, 'did:plc:fan', '2026-12-19', '2026-12-19T12:00:00+00:00', ?, 0, 'en')",
                     (uri, text))
        conn.execute("INSERT INTO post_teams (uri, team, score, via_tier) VALUES (?, ?, ?, ?)",
                     (uri, team, old, via))
    save("engine", "replaced the pistons and rings", "DET", 3)      # was 3, now 2
    save("win", "Pistons win", "DET", 3)                             # still 3
    save("names", "Joe Green won", "DET", 2)                         # 1+1+1 now 3: joins, weak
    save("writer", "lunch break", "DET", 0, via="writer")            # tiers aren't judged
    conn.commit()
    posts, tiered = rescore.load(conn, "2026-12-01")
    det = rescore.compare(posts, tiered, scoring.RULES, 3)["DET"]
    def keys(rows):
        return sorted(r[0].rsplit("/", 1)[1] for r in rows)
    assert keys(det["leave"]) == ["engine"]
    assert keys(det["join"]) == ["names"]
    assert keys(det["stay"]) == ["win"]
    assert keys(det["weak"]) == ["names"]
