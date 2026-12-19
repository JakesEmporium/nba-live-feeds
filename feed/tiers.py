"""Weekly job: sort accounts into tiers by how much of what they post is about the Pistons.

For each candidate account it reads the last 30 days of their posts from Bluesky's public
API, scores each one with feed/scoring.py, and works out their share: Pistons posts
(scoring 3+) out of all their posts. The cutoffs live in rules.toml under [tiers]:

    writer    share 50%+ and 5+ Pistons posts    -> every post auto-in
    gameday   share 25%+ and 10+ Pistons posts   -> auto-in 8am-midnight on game days
    gametime  share 10%+ and 10+ Pistons posts   -> auto-in around the game itself

Moving up happens on the run that earns it. Moving down waits until an account has been
below its tier for `demote_after_runs` runs in a row. An account with no posts at all
keeps its tier until it's been quiet for `keep_quiet_days`.

Which accounts get checked (at most `max_accounts_per_run`), in this order:
  1. pinned and seed accounts from accounts.local.toml, and everyone already in a tier
  2. authors with several saved posts in the database who aren't in a tier yet
  3. accounts followed by, or in starter packs made by, two or more writer/gameday accounts

Real account handles never go in the repo: seeds, pins and blocks are read from the
gitignored accounts.local.toml (see accounts.local.example.toml).

Run it from the repo root (on the Pi, a systemd timer runs it Sundays around 4am):

    .venv/bin/python -m feed.tiers
"""

import logging
import os
import sqlite3
import tomllib
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from feed import bsky, db
from feed.scoring import RULES_PATH, THRESHOLD, score

log = logging.getLogger("tiers")

LOCAL_ACCOUNTS = Path(os.environ.get("FEED_ACCOUNTS", "accounts.local.toml"))
TIER_ORDER = ["writer", "gameday", "gametime"]  # best first


@dataclass
class Level:
    name: str
    min_share: float
    min_pistons: int


@dataclass
class Settings:
    levels: list[Level]
    lookback_days: int = 30
    demote_after_runs: int = 2
    keep_quiet_days: int = 90
    max_accounts_per_run: int = 500


def load_settings(path: Path = RULES_PATH) -> Settings:
    tiers = tomllib.loads(path.read_text())["tiers"]
    levels = [Level(**level) for level in tiers.pop("level")]
    return Settings(levels=levels, **tiers)


def load_local(path: Path = LOCAL_ACCOUNTS) -> dict:
    """Seeds, pins and blocks from the local file: {seed: [...], pin: {...}, block: [...]}."""
    if not path.exists():
        return {"seed": [], "pin": {}, "block": []}
    local = tomllib.loads(path.read_text())
    return {
        "seed": local.get("seed", []),
        "pin": local.get("pin", {}),
        "block": local.get("block", {}).get("handles", []),
    }


def rank(tier: str | None) -> int:
    """Lower is better; no tier ranks below every tier."""
    return TIER_ORDER.index(tier) if tier in TIER_ORDER else len(TIER_ORDER)


def classify(posts: int, pistons: int, levels: list[Level]) -> str | None:
    """The best tier these 30-day numbers earn, or None."""
    if posts == 0:
        return None
    share = pistons / posts
    for level in levels:
        if share >= level.min_share and pistons >= level.min_pistons:
            return level.name
    return None


def next_tier(
    old: str | None,
    earned: str | None,
    runs_below: int,
    posts: int,
    last_post_at: str | None,
    now: datetime,
    settings: Settings,
) -> tuple[str | None, int, str]:
    """Decide an account's tier after this run. Returns (tier, runs_below, reason)."""
    if posts == 0 and old is not None:
        quiet_since = _parse(last_post_at)
        if quiet_since and now - quiet_since < timedelta(days=settings.keep_quiet_days):
            return old, runs_below, "no posts; kept"
        return None, 0, f"no posts in {settings.keep_quiet_days} days"

    if rank(earned) <= rank(old):
        return earned, 0, "earned" if earned != old else "unchanged"

    runs_below += 1
    if runs_below >= settings.demote_after_runs:
        return earned, 0, f"below {old} for {runs_below} runs"
    return old, runs_below, f"below {old} ({runs_below} of {settings.demote_after_runs})"


def _parse(stamp: str | None) -> datetime | None:
    if not stamp:
        return None
    try:
        parsed = datetime.fromisoformat(stamp.replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def gather_candidates(conn, api, local_dids: list[str], since: str, limit: int) -> dict[str, str]:
    """Pick which accounts to check this run. Returns {did: how it was found}."""
    found: dict[str, str] = {}

    def add(dids, via):
        for did in dids:
            if len(found) >= limit:
                return
            found.setdefault(did, via)

    add(local_dids, "seed")
    add(db.load_tiers(conn), "tier")
    add(db.frequent_authors(conn, since, limit), "saved_posts")

    # Accounts that two or more of the top tiers follow or list in a starter pack.
    top = [did for did, tier in db.load_tiers(conn).items() if tier in ("writer", "gameday")]
    counts: Counter = Counter()
    for did in top:
        try:
            shared = set(api.follows(did)) | set(api.starter_pack_members(did))
        except Exception as exc:  # one account's lists failing shouldn't stop the run
            log.warning("couldn't read follows for %s: %s", did, exc)
            continue
        counts.update(shared)
    add([did for did, n in counts.most_common() if n >= 2], "follows")
    return found


def check_account(api, did: str, since: str) -> tuple[int, int, str | None]:
    """Read an account's recent posts. Returns (posts, pistons posts, newest post time)."""
    records = api.recent_posts(did, since)
    pistons = sum(1 for r in records if score(r.get("text", "")).points >= THRESHOLD)
    newest = max((r.get("createdAt", "") for r in records), default=None)
    return len(records), pistons, newest


def run(conn: sqlite3.Connection, api=bsky, local: dict | None = None,
        settings: Settings | None = None, now: datetime | None = None) -> list[dict]:
    """Do one weekly re-sort. Returns the tier changes made (also saved to tier_changes)."""
    settings = settings or load_settings()
    local = local if local is not None else load_local()
    now = now or datetime.now(timezone.utc)
    since = (now - timedelta(days=settings.lookback_days)).isoformat()

    # Seeds, pins and blocks are handles; everything else works on DIDs.
    named = set(local["seed"]) | set(local["pin"]) | set(local["block"])
    profiles = {p["handle"]: p for p in api.profiles(sorted(named))} if named else {}
    for handle in named - set(profiles):
        log.warning("local account not found: %s", handle)
    pins = {profiles[h]["did"]: t for h, t in local["pin"].items() if h in profiles}
    blocks = {profiles[h]["did"] for h in local["block"] if h in profiles}
    seeds = [profiles[h]["did"] for h in local["seed"] if h in profiles]

    candidates = gather_candidates(
        conn, api, list(pins) + seeds, since, settings.max_accounts_per_run
    )
    handles = {p["did"]: p["handle"] for p in api.profiles(list(candidates))}

    changes = []
    for did, via in candidates.items():
        try:
            posts, pistons, newest = check_account(api, did, since)
        except Exception as exc:
            log.warning("couldn't read posts for %s: %s", handles.get(did, did), exc)
            continue

        old = db.get_account(conn, did) or {}
        old_tier = old.get("tier")
        last_post_at = newest or old.get("last_post_at")
        earned = classify(posts, pistons, settings.levels)

        if did in blocks:
            tier, runs_below, reason = None, 0, "blocked"
        elif did in pins:
            tier, runs_below, reason = pins[did], 0, "pinned"
        else:
            tier, runs_below, reason = next_tier(
                old_tier, earned, old.get("runs_below", 0), posts, last_post_at, now, settings
            )

        share = pistons / posts if posts else None
        db.save_account(conn, {
            "did": did, "handle": handles.get(did, old.get("handle")), "tier": tier,
            "posts_30d": posts, "pistons_30d": pistons, "share": share,
            "last_post_at": last_post_at, "runs_below": runs_below,
            "found_via": via, "checked_at": now.isoformat(),
        })
        if tier != old_tier:
            change = {
                "did": did, "handle": handles.get(did), "old_tier": old_tier,
                "new_tier": tier, "share": share, "pistons_30d": pistons,
                "reason": reason, "changed_at": now.isoformat(),
            }
            db.log_tier_change(conn, change)
            changes.append(change)

    report(conn, len(candidates), changes)
    return changes


def report(conn: sqlite3.Connection, checked: int, changes: list[dict]) -> None:
    """Write the weekly summary to the log (the journal, on the Pi)."""
    counts = Counter(db.load_tiers(conn).values())
    log.info("checked %d accounts; now %s", checked,
             ", ".join(f"{t} {counts.get(t, 0)}" for t in TIER_ORDER))
    for c in changes:
        share = f"{c['share']:.0%}" if c["share"] is not None else "-"
        log.info("  %s: %s -> %s (share %s, %s Pistons posts; %s)", c["handle"],
                 c["old_tier"] or "none", c["new_tier"] or "none", share,
                 c["pistons_30d"], c["reason"])
    if not changes:
        log.info("  no tier changes")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    conn = db.connect()
    try:
        run(conn)
    finally:
        conn.close()


if __name__ == "__main__":
    main()
