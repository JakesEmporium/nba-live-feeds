-- Database layout for the NBA feeds (SQLite).
-- The listener writes it; the feed server (later) and howardDB's ingest read it.
-- Safe to run more than once: every statement is IF NOT EXISTS.
-- This layout replaced the Pistons-only one in step 4b; feed/db.py refuses an old file.

-- One row per saved post: one that scored 3+ for a team, or whose author's tier let it in.
CREATE TABLE IF NOT EXISTS posts (
    uri          TEXT PRIMARY KEY,   -- at://did/app.bsky.feed.post/rkey
    author_did   TEXT NOT NULL,
    created_at   TEXT NOT NULL,      -- when the author posted (from the post), as written
    seen_at      TEXT NOT NULL,      -- when Jetstream saw it, UTC ISO 8601
    text         TEXT,               -- set to NULL if the author deletes the post
    extra_text   TEXT,               -- link card title/description and image alt text,
                                     -- scored with the text; NULL after a delete too
    is_reply     INTEGER NOT NULL,   -- 0 or 1
    reply_root   TEXT,               -- the thread's first post, if this is a reply
    langs        TEXT,               -- e.g. "en" or "en,es"
    deleted_at   TEXT                -- UTC ISO 8601, set when the author deletes it
);

-- The feed server will list newest posts first, skipping deleted ones.
CREATE INDEX IF NOT EXISTS posts_by_seen ON posts (seen_at DESC);

-- Which teams each saved post is about: every team it scored 1+ for, and every team
-- whose tier let it in. A team's feed takes rows with score >= 3 or a via_tier.
CREATE TABLE IF NOT EXISTS post_teams (
    uri       TEXT NOT NULL REFERENCES posts(uri),
    team      TEXT NOT NULL,         -- DET, BOS, ...
    score     INTEGER NOT NULL,
    via_tier  TEXT,                  -- 'writer' or 'team' if the author's tier for this
                                     -- team let it in; NULL if it's here on its score
    PRIMARY KEY (uri, team)
);

CREATE INDEX IF NOT EXISTS post_teams_by_team ON post_teams (team, uri);

-- Which phrases matched each post, per team (one row per team and phrase).
CREATE TABLE IF NOT EXISTS post_matches (
    uri      TEXT NOT NULL REFERENCES posts(uri),
    team     TEXT NOT NULL,
    phrase   TEXT NOT NULL,
    points   INTEGER NOT NULL,
    PRIMARY KEY (uri, team, phrase)
);

-- Small values the listener keeps between runs. The Jetstream cursor lives here.
CREATE TABLE IF NOT EXISTS state (
    key    TEXT PRIMARY KEY,
    value  TEXT NOT NULL
);

-- Accounts the weekly job (feed/tiers.py) has checked.
CREATE TABLE IF NOT EXISTS accounts (
    did           TEXT PRIMARY KEY,
    handle        TEXT,               -- latest known; can change, so match on did
    posts_30d     INTEGER,            -- posts in the 30 days before checked_at
    last_post_at  TEXT,               -- newest post seen, as written by Bluesky
    found_via     TEXT,               -- seed, team, tier, saved_posts, follows
    checked_at    TEXT                -- UTC ISO 8601 of the last weekly check
);

-- Each account's tier for each team it posts about (one row per account and team).
CREATE TABLE IF NOT EXISTS account_tiers (
    did             TEXT NOT NULL REFERENCES accounts(did),
    team            TEXT NOT NULL,
    tier            TEXT,             -- 'team', 'writer', 'gameday', 'gametime' or NULL
    team_posts_30d  INTEGER,          -- posts in the 30 days scoring 3+ for this team
    share           REAL,             -- team_posts_30d / accounts.posts_30d
    runs_below      INTEGER NOT NULL DEFAULT 0,  -- weekly runs in a row below its tier
    PRIMARY KEY (did, team)
);

-- Every tier change, for the weekly report and for howardDB.
CREATE TABLE IF NOT EXISTS tier_changes (
    did             TEXT NOT NULL,
    handle          TEXT,
    team            TEXT NOT NULL,
    old_tier        TEXT,
    new_tier        TEXT,
    share           REAL,
    team_posts_30d  INTEGER,
    reason          TEXT,
    changed_at      TEXT NOT NULL
);
