# pistons-live-feed

A personal Bluesky custom feed (a "feed generator") for live Detroit Pistons game chatter.

Status: **building**. Listener steps 1 (connect), 2 (scoring) and 3 (database) are done. This file records
the decisions made so far, so they don't depend on any one chat session.

## How it fits together

```
Jetstream ──► listener ──► SQLite ◄── feed server ◄── Bluesky app servers ◄── you scrolling
              (matching)   (posts)      (skeleton)      (fill in the posts)
```

1. **Listener (firehose consumer):** reads posts from Jetstream, scores each one against the
   matching rules, and stores matching posts (full details, see howardDB integration) in SQLite. Saves its stream
   cursor about once a minute (not every post) to spare the Pi's SD card.
2. **Feed server:** answers `app.bsky.feed.getFeedSkeleton` with a list of post URIs only.
   Also serves `/.well-known/did.json` and `app.bsky.feed.describeFeedGenerator`.
3. **Feed record:** an `app.bsky.feed.generator` record on the owner's account, pointing at
   `did:web:<hostname>`. The hostname must never change once published.

**Two programs** (settled): the listener and the feed server run as separate systemd
services, so a listener crash or restart doesn't blank the feed. Both use the same SQLite
file in **WAL mode**.

## Code

Python 3.13 (the Pi runs 3.13.5) and plain SQL. Claude writes the code; the owner reviews
it and makes the decisions.

### Layout

```
feed/                 the feed's code
  listener.py         reads Jetstream, scores posts, saves the Pistons ones
  scoring.py          scores a post's text against rules.toml
  rules.toml          the word lists and points: edit words here, not in code
  schema.sql          the database tables, in plain SQL
  db.py               every database read and write
  (later)             server.py
tests/                pytest tests (scoring; database and listener)
requirements.txt      exact library versions the feed needs
requirements-dev.txt  extra tools for development only (pytest)
```

### Setup decisions

| Decision | Choice | Why |
|---|---|---|
| Libraries | A virtual environment (`.venv`) plus `requirements.txt` with exact versions | Keeps this project's libraries separate from the system and other projects (Raspberry Pi OS blocks system-wide `pip install`); the Pi gets exactly what was tested |
| Jetstream library | `websockets`, simple (non-async) mode | Reads as a plain loop: connect, receive, handle |
| Jetstream server | `jetstream2.us-east.bsky.network` (Bluesky's own) | Change it with the `JETSTREAM_URL` environment variable, no code edit |
| Database | Python's built-in `sqlite3`, plain SQL, no ORM | Readable queries; nothing extra to install |
| Word lists | `feed/rules.toml`, read with Python's built-in `tomllib` | Change words and points without touching code; git shows each change as a readable diff |
| Matching | Case-insensitive, whole words, trailing 's allowed, each phrase once per post, a shorter phrase inside a longer match doesn't count again | Stops "Cade Cunningham" scoring 3 + 2, and "cascade" matching "cade" |
| Languages | Score posts tagged English or untagged; skip others | Cuts most of the stream cheaply |
| Roster (stand-in) | ESPN's roster as of 2026-12-17, typed into `rules.toml` | Replaced by a live ESPN fetch before every game in a later step. ESPN's formal names need aliases ("Ronald Holland II" = "Ron Holland"); suffixes like II and Jr. are dropped automatically |
| Tests | pytest, dev-only | Tests read as plain "this post should score 3"; the Pi doesn't need it |
| Matched phrases | Their own table, `post_matches` (one row per phrase) | Easy SQL for tuning ("which phrase lets in the most posts?") and clean for howardDB |
| Deleted posts | Text set to NULL, `deleted_at` set, row kept; the feed will skip it | Respects the author's deletion everywhere; howardDB can see the flag and remove its copy |
| Edited posts | Ignored (Bluesky added editing in Dec 2026) | Rare; a saved post keeps its original text |
| Cursor | Saved about once a minute, and on shutdown (Ctrl+C or systemd's stop signal) | Spares the SD card; a restart picks up where it stopped |
| Resuming | From the saved cursor minus 5 seconds; already-saved posts are skipped (`uri` is the primary key) | The overlap means nothing falls in a gap |
| Reconnecting | Forever, waiting 1, 2, 4... up to 60 seconds between tries | Recovers fast from blips without hammering Jetstream |
| Output | Python's `logging` (timestamps and levels) | Reads cleanly in the Pi's system log |
| Database file | `data/feed.sqlite` by default; set `FEED_DB` to move it | `data/` is ignored by git; the Pi's location is picked in hosting |
| Keeping posts | Forever, for now | Small, and howardDB wants the history |
| Not yet | Compression | Only if bandwidth turns out to matter |

### A virtual environment, briefly

`.venv` is a folder inside the project holding this project's own libraries, using the
machine's Python. It isn't committed to git (it's large and machine-specific);
`requirements.txt` lists what goes in it, so any machine can rebuild the same one.

### Running it

From the repo root, once per machine:

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

Then run the listener (saves live posts scoring 3+ to `data/feed.sqlite` and logs each one; Ctrl+C stops it):

```sh
.venv/bin/python -m feed.listener
```

After pulling changes that touch `requirements.txt`, run the `pip install` line again.

To run the tests (development machines only):

```sh
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest
```

### Checks of the scoring (2026-12-17)

- 17 tests pass, including the 7 hand-scored posts.
- 40,000 random English Bluesky posts: **0** reach 3.
- Creator posts this season: 1,079 of 2,408 (45%) pass on words alone (up from 30% with
  the first draft rules); the creator exemption covers the rest.
- Fan replies: 46 of 350 pass on words alone, before the bio bonus.

### Checks of the database (2026-12-18)

- 26 tests pass, including saving, replays saved once, deletes, ignored edits and the cursor.
- Live run: stopped and restarted; the second run resumed from the exact moment the first
  stopped. The database is in WAL mode.

## howardDB integration (settled)

Matched posts are ingested into **howardDB's bronze layer**. The feed stays independent:

```
Jetstream → listener → feed's SQLite ──(howardDB ingest, read-only)──► raw files → dbt → bronze
                          ▲
                     feed server reads this
```

- The feed keeps its **own SQLite**: it must serve around the clock, and howardDB's DuckDB
  allows one writer at a time (dbt rebuilds it), so the listener never writes into it.
- A howardDB ingest script (in the howardDB repo, later) reads the feed's SQLite read-only
  and writes raw files the howardDB way.
- So the feed saves **full post details**, not just addresses: text, author DID, created
  time, reply or not, score, which rules matched, and the game it belongs to (if any).
- howardDB domain: **`social`** (settled), so posts land in `bronze_social` and can meet
  `nba` data in gold.
- Labeled as the **Pistons Bluesky listener** so it can't be mistaken for general Bluesky
  data: raw files under `domain=social/source=bluesky/dataset=pistons_listener`, bronze
  table `bronze_social.bluesky_pistons_listener`.
- Deleted posts: the feed sets `text` to NULL and fills `deleted_at`. Open: how howardDB's
  ingest carries that through, since its raw layer keeps data as fetched.

## Matching rules

A post is in the feed if **either**:

- its author is on the **creator list** (every post, replies included), or
- it scores **3 or more points**. Replies are scored the same way as top-level posts.

The approach is generous first: let things in, then tighten any rule that pollutes the feed.

### Pistons signals (always active)

| Signal | Points | Notes |
|---|---|---|
| Pistons, Piston | 3 | Engine/car uses are rare, and Motor City adjacent enough to accept |
| Ausar | 3 | Uncommon name |
| LCA / Little Caesars Arena | 3 | If "LCA" gets noisy, match only all-caps |
| Cade | 2 | Common name, needs one more signal |
| Detroit | 1 | Also means Lions, Tigers, the city |
| Game words | 1 | The settled list below (halftime, turnovers, rebounds...) |

The words and points below are kept in `feed/rules.toml`, which is what the code uses.

### Three kinds of word lists

| List | Example | Maintained by | Turns off when |
|---|---|---|---|
| Roster names | Kevin Huerter, Duren | Automatic roster data | Player leaves the team |
| Roster nicknames | Woo → Javonte Green (1), Red Velvet → Kevin Huerter (1) | Owner | Player leaves the team |
| Permanent | bball paul (3) | Owner | Owner removes it |

Settled: **bball paul = 3, permanent** (stays even if Paul Reed leaves). **Woo = 1** and
**Red Velvet = 1**, roster nicknames (both words have common other meanings).

### Word analysis (Dec 2026)

Compared 2,758 Pistons-group posts (8 creators' posts this season + 350 fan replies) with
28,800 random English posts from Jetstream. "Pistons" appeared in 516 group posts and
0 random ones. Hand-scored samples agreed with these tiers. **Settled for v1:**

- **3:** unusual names (Ausar, Duren, Daniss, Okorie, Huerter, Bickerstaff, Trajan);
  any current player's full name; LCA / Little Caesars Arena; #DetroitPistons,
  #DetroitBasketball, #Pistons; "Detroit basketball"; "Deeetroit".
- **2:** JB, Tolu, Ebuka, Chaz, "the Cruise" / Motor City Cruise, Specter (jersey edition).
- **1:** Detroit; common first/last names alone (Holland, Collins, Reed, Robinson,
  Thompson, Jenkins, Joe, Jalen, Ron, Paul); JD; game words (halftime, turnovers,
  rebounds, assists, free throws, buzzer, layup, lob, injury report, questionable,
  starters, first half, from deep).

Findings: hashtags and team nicknames ("Bad Boys" etc.) are rare; only 30% of creator
posts would pass without the creator exemption.

### Author bio bonus

When a post scores **1 or 2**, look up the author's bio and display name (cached, re-checked
about weekly; store only yes/no flags, not the bio):

| Bio or display name contains | Bonus |
|---|---|
| Pistons, #DetroitBasketball, Deeetroit | +2 |
| Detroit (only) | +1 |

Posts scoring 0 never trigger a lookup. A bio word the post already scored on doesn't count
again (post "Detroit" + bio "Detroit" adds nothing). Sample check: rescued 15 of 48 low-scoring fan
replies; let in 0 of 238 random low scorers' posts with a Pistons bio (1 had Detroit, a
Lions/fantasy post, which the smaller +1 keeps out). Lookups batch 25 profiles per request.

### Creator list

- Posts from listed creator accounts always go in, replies included (game threads are
  mostly self-replies).
- Store each creator's **DID**, not their handle (handles can change).

### Game window (opponent signals)

On game days, from **5 hours before tipoff to 4 hours after**, opponent signals also count:

| Opponent signal | Points |
|---|---|
| City + team name ("Miami Heat") | 3 |
| Player full name | 3 |
| Team name alone ("Heat") | 1 |
| Player first or last name only | 1 |

Opposing fans' posts are allowed in.

**Opponent bio bonus (settled, built with the game window).** During a game window, the
same bio lookup that serves the Pistons bonus (posts scoring 1 or 2) also checks for the
opponent:

| Bio contains | Bonus |
|---|---|
| City + team ("Boston Celtics") or a team hashtag (`#Celtics`, `#BostonCeltics`) | +2 |
| Team name alone ("Celtics") | +1 |
| City alone ("Boston") | +1, **only if the post already has opponent points from something other than the city** (team name, a player's name...); otherwise 0 |

- The city never doubles up: a post's own city mention scores nothing, so "Boston" in the
  post plus "Boston" in the bio stays at 0.
- **No word counts twice:** a bio word that the post already scored on adds nothing
  (a hashtag counts as the same word: `#Celtics` = Celtics). Applies to the Pistons bio
  bonus too.
- Examples: "Celtics" (1) + "Boston" bio = 2; "Jaylen Brown" (1) + "Boston" bio = 2;
  "Jaylen Brown" (1) + "#Celtics" bio = 3, in; "Celtics" (1) + "#Celtics" bio = 1 (same
  word); "Celtics" (1) + "Boston Celtics" bio = 2 (only Boston is new).
- Pistons and opponent bio bonuses don't stack; the larger one counts.
- Each looked-up bio is checked against all 30 teams at once, and the cache stores only
  which teams it mentions (e.g. `DET,BOS`), never the bio text. Re-checked about weekly.
- Team terms (city, team name, generated hashtags) come from ESPN's team data, not hand
  lists. Fan hashtags like `#HeatCulture` could be an optional hand list later.

**Data source (settled): ESPN's public JSON** for the schedule, tipoff times and both
rosters. No key needed, but it's unofficial and can change without notice, so: **if a fetch
fails, keep the last good data** and log a warning. Confirmed working 2026-12-17: the Pistons
roster (18 players, with injury entries) and the full schedule (82 games, tipoff times in UTC,
home/away) both answered.

**Before every game**, refresh both rosters (Pistons and opponent) in the same step that
fetches the opponent and tipoff time, early enough to cover the 5-hour pregame window.
Traded players' names and roster nicknames turn off; new ones turn on.

## Open items

- How howardDB's ingest carries deletions through (see howardDB integration).

Next: listener step 4, the extras: creator list, author bio bonus, then the game window
with ESPN schedule and rosters.

## At launch

- Schedule a reminder for **one month after launch** to review how the feed is working and
  tune the rules (junk getting in, good posts missing).

## Later (not v1)

- Occasional trend analysis: compare words in the feed's posts against a random sample of
  Bluesky posts (the same lift method as the Dec 2026 analysis) to spot new nicknames,
  hashtags and slang. Output is a list of suggestions for the owner to approve, not
  automatic rule changes.

- Feed interactions: "Show more / Show less like this" via `app.bsky.feed.sendInteractions`,
  logged with which rules matched, to guide tightening.

## Hosting plan

Raspberry Pi 4, own system user, systemd services, public HTTPS via Tailscale Funnel.
Admin over Tailscale (SSH via the Tailscale web console from the phone). The repo is
public, so the Pi deploys with a plain `git clone` / `git pull` (no key needed).

## Personal-info check

Two checks run [gitleaks](https://github.com/gitleaks/gitleaks) with the same rules
(copied from howardDB):

- **Before each commit**, a pre-commit hook scans what you staged.
- **On every push and pull request**, the `pii-scan` GitHub Action scans the whole history.

The rules come in two parts:

- `.gitleaks.toml` (committed): gitleaks' built-in secret rules plus generic rules for
  email addresses, US phone numbers, private and Tailscale IPs, public IPv6 addresses, Tailscale hostnames and
  keys, Bluesky app passwords and home-folder paths. They name no one, so they are safe to publish.
- `.gitleaks.local.toml` (gitignored): your name, home address and the Pi's real name, which can't be
  written as a pattern without leaking them. CI rebuilds it from the repository secret
  `GITLEAKS_LOCAL_CONFIG`. This project keeps its own list, separate from howardDB's.

Once per clone (gitleaks and pre-commit are already installed if howardDB works on that
machine):

```sh
pre-commit install
cp .gitleaks.local.example.toml .gitleaks.local.toml   # then put your real values in it
tools/pii_scan.sh --all                                 # should end with "no leaks found"
```

When you change `.gitleaks.local.toml`, paste its whole contents into the
`GITLEAKS_LOCAL_CONFIG` secret (Settings > Secrets and variables > Actions).

## Never commit

- The Bluesky app password (or any `.env` file)
- The SQLite database
- `.gitleaks.local.toml`
