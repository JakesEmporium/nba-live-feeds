-- Database layout for the Pistons feed (SQLite).
-- The listener writes it; the feed server (later) and howardDB's ingest read it.
-- Safe to run more than once: every statement is IF NOT EXISTS.

-- One row per matched post.
CREATE TABLE IF NOT EXISTS posts (
    uri          TEXT PRIMARY KEY,   -- at://did/app.bsky.feed.post/rkey
    author_did   TEXT NOT NULL,
    created_at   TEXT NOT NULL,      -- when the author posted (from the post), as written
    seen_at      TEXT NOT NULL,      -- when Jetstream saw it, UTC ISO 8601
    text         TEXT,               -- set to NULL if the author deletes the post
    is_reply     INTEGER NOT NULL,   -- 0 or 1
    reply_root   TEXT,               -- the thread's first post, if this is a reply
    langs        TEXT,               -- e.g. "en" or "en,es"
    score        INTEGER NOT NULL,
    game_id      TEXT,               -- filled in once the game window exists
    deleted_at   TEXT,               -- UTC ISO 8601, set when the author deletes it
    via_tier     TEXT                -- 'writer', 'gameday' or 'gametime' if the author's
                                     -- tier let it in; NULL if it got in on its score
);

-- The feed server will list newest posts first, skipping deleted ones.
CREATE INDEX IF NOT EXISTS posts_by_seen ON posts (seen_at DESC);

-- Which phrases matched each post (one row per phrase), for tuning and howardDB.
CREATE TABLE IF NOT EXISTS post_matches (
    uri      TEXT NOT NULL REFERENCES posts(uri),
    phrase   TEXT NOT NULL,
    points   INTEGER NOT NULL,
    PRIMARY KEY (uri, phrase)
);

-- Small values the listener keeps between runs. The Jetstream cursor lives here.
CREATE TABLE IF NOT EXISTS state (
    key    TEXT PRIMARY KEY,
    value  TEXT NOT NULL
);

-- Accounts the weekly job (feed/tiers.py) has checked, and their current tier.
CREATE TABLE IF NOT EXISTS accounts (
    did           TEXT PRIMARY KEY,
    handle        TEXT,               -- latest known; can change, so match on did
    tier          TEXT,               -- 'writer', 'gameday', 'gametime' or NULL
    posts_30d     INTEGER,            -- posts in the 30 days before checked_at
    pistons_30d   INTEGER,            -- of those, how many score 3+
    share         REAL,               -- pistons_30d / posts_30d
    last_post_at  TEXT,               -- newest post seen, as written by Bluesky
    runs_below    INTEGER NOT NULL DEFAULT 0,  -- weekly runs in a row below its tier
    found_via     TEXT,               -- seed, saved_posts, follows, starter_pack
    checked_at    TEXT                -- UTC ISO 8601 of the last weekly check
);

-- Every tier change, for the weekly report and for howardDB.
CREATE TABLE IF NOT EXISTS tier_changes (
    did          TEXT NOT NULL,
    handle       TEXT,
    old_tier     TEXT,
    new_tier     TEXT,
    share        REAL,
    pistons_30d  INTEGER,
    reason       TEXT,
    changed_at   TEXT NOT NULL
);
