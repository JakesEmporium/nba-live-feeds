"""Tests for feed/games.py (windows, ESPN parsing, keeping last good data), rosters from
the database, the listener on game days, and the team feed query. No network: ESPN is
faked. Run with: .venv/bin/python -m pytest
"""

import json
from datetime import datetime, timezone

import pytest

from feed import db, games, scoring
from feed.listener import Live, games_now, handle_message, load_live

# A Pistons home game against the Lakers: 7pm Eastern on Sat 19 Dec 2026 (00:00 UTC).
TIPOFF = "2026-12-20T00:00:00+00:00"


def game(tipoff=TIPOFF, home="DET", away="LAL", status="STATUS_SCHEDULED", time_known=1,
         game_id="g1"):
    return {"game_id": game_id, "tipoff": tipoff, "time_known": time_known, "home": home,
            "away": away, "season_type": "regular", "status": status}


def utc(text):
    return datetime.fromisoformat(text).replace(tzinfo=timezone.utc)


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "test.sqlite")
    yield c
    c.close()


# --- Windows ------------------------------------------------------------------------------

def test_windows_follow_each_teams_own_clock():
    det, lal = sorted(games.windows(game()), key=lambda w: w["team"])
    # Pistons: 8am-midnight Eastern, tipoff 7pm Eastern.
    assert (det["gameday_start"], det["gameday_end"]) == (
        "2026-12-19T13:00:00+00:00", "2026-12-20T05:00:00+00:00")
    assert (det["gametime_start"], det["gametime_end"]) == (
        "2026-12-19T23:00:00+00:00", "2026-12-20T05:00:00+00:00")
    # Lakers: 8am-midnight Pacific; the gametime window is the same for both teams.
    assert (lal["gameday_start"], lal["gameday_end"]) == (
        "2026-12-19T16:00:00+00:00", "2026-12-20T08:00:00+00:00")
    assert lal["gametime_start"] == det["gametime_start"] and lal["opponent"] == "DET"


def test_a_late_tipoff_runs_past_midnight():
    # 10:30pm Eastern tipoff: gametime runs to 3:30am Eastern, past the gameday's midnight.
    det = next(w for w in games.windows(game("2026-12-20T03:30:00+00:00", away="LAL"))
               if w["team"] == "DET")
    assert det["gameday_end"] == "2026-12-20T05:00:00+00:00"
    assert det["gametime_end"] == "2026-12-20T08:30:00+00:00"
    assert games_now([det], "2026-12-20T07:00:00+00:00")["DET"]["gameday"]


def test_postponed_games_have_no_windows():
    assert games.windows(game(status="STATUS_POSTPONED")) == []


def test_no_gametime_until_the_tipoff_time_is_known():
    det = next(w for w in games.windows(game(time_known=0)) if w["team"] == "DET")
    assert det["gametime_start"] is None and det["gameday_start"] == "2026-12-19T13:00:00+00:00"


# --- Reading ESPN -------------------------------------------------------------------------

def event(home, away, season_type=2, date="2026-12-20T00:00Z", event_id="1"):
    return {"id": event_id, "date": date, "season": {"type": season_type},
            "competitions": [{"timeValid": True, "status": {"type": {"name": "STATUS_SCHEDULED"}},
                              "competitors": [{"homeAway": "home", "team": {"abbreviation": home}},
                                              {"homeAway": "away", "team": {"abbreviation": away}}]}]}


def test_parse_maps_espn_codes_and_skips_other_games():
    assert games.parse_game(event("GS", "NY"))["home"] == "GSW"
    assert games.parse_game(event("DET", "LAL", season_type=1)) is None    # preseason
    assert games.parse_game(event("STARS", "WORLD")) is None                # All-Star
    assert games.parse_game(event("DET", "MIA", season_type=5))["season_type"] == "play-in"


class FakeESPN:
    """Answers like ESPN; `fail` makes every request raise."""

    def __init__(self, fail=False, short_roster=None):
        self.fail, self.short_roster = fail, short_roster

    def __call__(self, url):
        if self.fail:
            raise OSError("ESPN is down")
        if "/scoreboard" in url:
            day = url.rsplit("=", 1)[1]
            return {"events": [event("DET", "LAL", event_id="g1")] if day == "20261219" else []}
        if url.endswith("/teams"):
            teams = [{"team": {"abbreviation": "DET", "id": "8"}},
                     {"team": {"abbreviation": "BOS", "id": "2"}}]
            return {"sports": [{"leagues": [{"teams": teams}]}]}
        team_id = url.split("/teams/")[1].split("/")[0]
        size = 3 if team_id == self.short_roster else 12
        return {"athletes": [{"fullName": f"Player {team_id}-{n}"} for n in range(size)]}


NOW = utc("2026-12-19T15:00:00")


def test_run_saves_games_windows_and_rosters(conn):
    games.run(conn, FakeESPN(), NOW)
    assert conn.execute("SELECT game_id, home, away FROM games").fetchall() == [("g1", "DET", "LAL")]
    assert conn.execute("SELECT COUNT(*) FROM game_windows").fetchone() == (2,)
    assert sorted(db.load_rosters(conn)) == ["BOS", "DET"]


def test_a_failed_fetch_keeps_the_last_good_data(conn):
    games.run(conn, FakeESPN(), NOW)
    games.run(conn, FakeESPN(fail=True), NOW)
    assert conn.execute("SELECT COUNT(*) FROM games").fetchone() == (1,)
    assert len(db.load_rosters(conn)["DET"]["players"]) == 12


def test_an_odd_roster_is_not_saved(conn):
    games.run(conn, FakeESPN(), NOW)
    games.run(conn, FakeESPN(short_roster="8"), NOW)  # ESPN sends 3 Pistons
    assert len(db.load_rosters(conn)["DET"]["players"]) == 12


def test_a_postponement_removes_the_windows(conn):
    db.save_game(conn, game(), games.windows(game()), "now")
    postponed = game(status="STATUS_POSTPONED")
    db.save_game(conn, postponed, games.windows(postponed), "later")
    assert conn.execute("SELECT COUNT(*) FROM game_windows").fetchone() == (0,)


# --- Rosters from the database --------------------------------------------------------------

def test_traded_players_words_move_with_the_daily_roster():
    rosters = {"DET": {"players": ["Ausar Thompson"]},
               "BOS": {"players": ["Cade Cunningham"]}}
    rules = scoring.load_rules(rosters=rosters)
    assert scoring.score("Cade", rules)["BOS"].points == 2
    assert "DET" not in scoring.score("Cade", rules)


def test_listener_rebuilds_rules_from_saved_rosters(conn):
    db.save_roster(conn, "BOS", ["Cade Cunningham"], "now")
    live = load_live(conn, NOW)
    assert scoring.score("Cade Cunningham", live.rules)["BOS"].points == 5
    assert load_live(conn, NOW, live).rules is live.rules  # unchanged rosters: not rebuilt


# --- The listener and the feed on a game day ---------------------------------------------

def message(text, did, at, rkey):
    time_us = int(utc(at).timestamp() * 1_000_000)
    record = {"text": text, "langs": ["en"], "createdAt": at + "Z"}
    return json.dumps({"did": did, "time_us": time_us, "kind": "commit",
                       "commit": {"operation": "create", "collection": "app.bsky.feed.post",
                                  "rkey": rkey, "record": record}})


TIERS = {
    "did:plc:det-gameday": {"DET": "gameday"},
    "did:plc:det-gametime": {"DET": "gametime"},
    "did:plc:lal-gameday": {"LAL": "gameday"},
    "did:plc:lal-gametime": {"LAL": "gametime"},
}


@pytest.fixture
def game_day(conn):
    db.save_game(conn, game(), games.windows(game()), "now")
    live = Live(tiers=TIERS, windows=db.load_windows(conn, "2026-12-18", "2026-12-21"))
    posts = [
        # (text, author, UTC time, rkey)
        ("Lunch first", "did:plc:det-gameday", "2026-12-19T12:00:00", "early"),     # 7am ET
        ("Lunch first", "did:plc:det-gameday", "2026-12-19T14:00:00", "det-gd"),     # 9am ET
        ("Parking tips", "did:plc:det-gametime", "2026-12-19T20:00:00", "det-gt-early"),
        ("Parking tips", "did:plc:det-gametime", "2026-12-19T23:30:00", "det-gt"),
        ("Road trip notes", "did:plc:lal-gameday", "2026-12-19T14:30:00", "lal-gd"),  # 6:30am PT
        ("Courtside", "did:plc:lal-gametime", "2026-12-20T01:00:00", "lal-gt"),
        ("Lakers win by 20", "did:plc:fan", "2026-12-20T02:00:00", "lal-fan"),
        ("Lakers win by 20 again", "did:plc:fan", "2026-12-21T02:00:00", "lal-fan-next-day"),
        ("Celtics win again", "did:plc:fan", "2026-12-20T02:00:00", "bos-fan"),
        ("Pistons win", "did:plc:fan", "2026-12-20T04:00:00", "det-fan"),
    ]
    for text, did, at, rkey in posts:
        handle_message(conn, message(text, did, at, rkey), live)
    return conn


def rkeys(rows):
    return [uri.rsplit("/", 1)[1] for uri, _ in rows]


def test_tier_posts_are_saved_only_in_their_windows(game_day):
    saved = {r[0].rsplit("/", 1)[1] for r in game_day.execute("SELECT uri FROM posts")}
    assert "early" not in saved and "det-gt-early" not in saved
    assert {"det-gd", "det-gt", "lal-gd", "lal-gt"} <= saved
    # The Lakers' gameday account at 6:30am Pacific: before the Lakers' own window, but
    # inside the Pistons', so it's saved and tagged with the game.
    assert game_day.execute(
        "SELECT via_tier, game_id FROM post_teams WHERE uri LIKE '%lal-gd'").fetchall() == [
        ("gameday", "g1")]


def test_pistons_feed_takes_both_fan_bases_during_the_game(game_day):
    # The Lakers' side only during gametime (6pm to midnight Eastern): their gameday
    # account's morning post stays out of the Pistons feed.
    assert rkeys(db.team_feed(game_day, "DET")) == [
        "det-fan", "lal-fan", "lal-gt", "det-gt", "det-gd"]


def test_opponent_posts_before_gametime_stay_out(game_day, conn):
    live = Live(windows=db.load_windows(conn, "2026-12-18", "2026-12-21"))
    handle_message(conn, message("Lakers fans feeling sharp", "did:plc:fan", "2026-12-19T18:00:00",
                                 "lal-fan-afternoon"), live)
    assert "lal-fan-afternoon" not in rkeys(db.team_feed(conn, "DET"))
    assert "lal-fan-afternoon" in rkeys(db.team_feed(conn, "LAL"))


def test_lakers_feed_uses_the_lakers_clock(game_day):
    feed = rkeys(db.team_feed(game_day, "LAL"))
    assert "lal-gd" not in feed                       # 6:30am Pacific: before its window
    assert {"lal-fan", "lal-fan-next-day", "det-fan", "lal-gt", "det-gt"} <= set(feed)
    assert "bos-fan" not in feed


def test_opponent_posts_need_the_game(game_day):
    assert "lal-fan-next-day" not in rkeys(db.team_feed(game_day, "DET"))
    assert "bos-fan" not in rkeys(db.team_feed(game_day, "DET"))


def test_feed_skips_deleted_posts_and_pages_back(game_day):
    uri = game_day.execute("SELECT uri FROM posts WHERE uri LIKE '%det-fan'").fetchone()[0]
    db.mark_deleted(game_day, uri, "2026-12-20T05:00:00+00:00")
    first = db.team_feed(game_day, "DET", limit=2)
    assert rkeys(first) == ["lal-fan", "lal-gt"]
    assert rkeys(db.team_feed(game_day, "DET", limit=2, before=first[-1])) == ["det-gt", "det-gd"]


# --- Replies -------------------------------------------------------------------------------

def reply(text, did, at, rkey, root_rkey, root_did="did:plc:fan"):
    raw = json.loads(message(text, did, at, rkey))
    root = {"uri": f"at://{root_did}/app.bsky.feed.post/{root_rkey}", "cid": "x"}
    raw["commit"]["record"]["reply"] = {"root": root, "parent": root}
    return json.dumps(raw)


def test_replies_need_their_thread_in_the_feed(conn):
    live = Live(tiers={"did:plc:det-writer": {"DET": "writer"}}, windows=[])
    at = "2026-12-19T15:00:00"
    for raw in [
        message("Pistons win", "did:plc:fan", at, "det-root"),
        reply("#Pistons defense all night", "did:plc:other", at, "det-reply", "det-root"),
        message("Celtics win", "did:plc:fan", at, "bos-root"),
        reply("#Pistons fans watching this", "did:plc:other", at, "under-bos", "bos-root"),
        reply("#Pistons fans forever", "did:plc:other", at, "under-unsaved", "never-saved"),
        message("Long night of film", "did:plc:det-writer", at, "writer-root"),
        reply("Part two", "did:plc:det-writer", at, "writer-reply", "writer-root",
              root_did="did:plc:det-writer"),
    ]:
        handle_message(conn, raw, live)
    feed = set(rkeys(db.team_feed(conn, "DET")))
    assert {"det-root", "det-reply", "writer-root", "writer-reply"} <= feed
    assert "under-bos" not in feed and "under-unsaved" not in feed


# --- The bar for accounts without a tier ----------------------------------------------------

def test_accounts_without_a_tier_need_one_more_signal(conn):
    at = "2026-12-19T15:00:00"
    for raw in [message("Replaced the pistons", "did:plc:stranger", at, "engine"),
                message("Detroit Pistons", "did:plc:stranger", at, "two-signals"),
                message("Pistons, man", "did:plc:regular", at, "regular"),
                message("Celtics, man", "did:plc:regular", at, "other-team")]:
        handle_message(conn, raw)
    # A tier earned after the post was saved counts at once, for that team only; a
    # gametime account's 3-point posts count outside the gametime window too.
    db.save_account(conn, {"did": "did:plc:regular", "handle": "regular.example.com", "posts_30d": 50,
                           "last_post_at": at, "found_via": "saved_posts", "checked_at": at})
    assert rkeys(db.team_feed(conn, "DET")) == ["two-signals"]
    db.save_account_tier(conn, {"did": "did:plc:regular", "team": "DET", "tier": "gametime",
                                "team_posts_30d": 10, "share": 0.2, "runs_below": 0})
    assert set(rkeys(db.team_feed(conn, "DET"))) == {"two-signals", "regular"}
    assert rkeys(db.team_feed(conn, "BOS")) == []
