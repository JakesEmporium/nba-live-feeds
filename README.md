# nba-live-feeds

Bluesky custom feeds (a "feed generator") for NBA chatter, one per team: posts about the
team from fans, writers and the team itself, opening up on game nights to the whole
conversation, opposing fans included. It started as a personal Detroit Pistons feed; the
engine scores every post for all 30 teams, and all 30 feeds are live. A general NBA feed
comes next (step 8).

Status: **live since 2026-12-19.** All 30 team feeds are published on the owner's account
(titled by team, e.g. "Detroit Pistons") and served from a Raspberry Pi through Tailscale
Funnel. Steps 1-7 are done:

| Step | What | Done |
|---|---|---|
| 1-3 | Listener: Jetstream, scoring, database | 2026-12-17/18 |
| 4a | Account tiers (weekly job) | 2026-12-19 |
| 4b | All 30 teams; games, game windows and opponents | 2026-12-19 |
| 5 | Feed server | 2026-12-19 |
| 6 | Pi setup (systemd units) | 2026-12-19 |
| 7 | Going live: Funnel, the publish script, show more / show less feedback | 2026-12-19 |

**Now (first week):** watch the feeds and collect "Show less" taps; see
how the 5-point scale holds up ("Scoring since 2026-12-19"); run the 9-day model trial
(2026-12-20 to 28, review 12-29; see "The 9-day trial"). **Then:** the moderation plan (about 2026-12-26), the general NBA feed and
each team's review (step 8), and the one-month review (about 2027-01-19).

This file records the decisions made so far, so they don't depend on any one chat session.

## How it fits together

```
Jetstream ──► listener ──► SQLite ◄── feed server ◄── Tailscale ◄── Bluesky app ◄── readers
              (matching)   (posts)      (skeleton)      Funnel       servers
                             ▲             │
                             │             └──► feedback.sqlite (show more / show less taps)
                          checker ◄──► mini PC (Ollama: labels new posts; "The model check")
```

1. **Listener (firehose consumer):** reads posts from Jetstream, scores each one against the
   matching rules, and stores matching posts (full details, see howardDB integration) in SQLite. Saves its stream
   cursor about once a minute (not every post) to spare the Pi's SD card.
2. **Feed server:** answers `app.bsky.feed.getFeedSkeleton` with a list of post URIs only.
   Also serves `/.well-known/did.json` and `app.bsky.feed.describeFeedGenerator`.
3. **Feed record:** an `app.bsky.feed.generator` record on the owner's account, pointing at
   `did:web:<hostname>`. Moving the server means updating the 30 records' hostname with
   `tools/publish_feeds.py`; the feeds' links (owner's DID plus feed name) stay the same.

**Two programs** (settled): the listener and the feed server run as separate systemd
services, so a listener crash or restart doesn't blank the feed. Both use the same SQLite
file in **WAL mode**.

## Code

Python 3.13 (the Pi runs 3.13.5) and plain SQL. Claude writes the code; the owner reviews
it and makes the decisions.

### Layout

```
feed/                 the feed's code
  listener.py         reads Jetstream, scores posts for every team, saves the NBA ones
  scoring.py          scores a post (text, link card, alt text) against rules/
  schema.sql          the database tables, in plain SQL
  db.py               every database read and write
  tiers.py            weekly job: sorts accounts into tiers for each team
  games.py            twice-daily job: ESPN games, each team's windows, today's rosters
  bsky.py             reads Bluesky's public API (profiles, recent posts, follows)
  server.py           the feed server: answers Bluesky's requests for the 30 feeds
  checker.py          the model check: labels saved posts with a small model on the mini PC
  labels.py           the model's prompt, and reading its answers
  feedback.py         readers' show more / show less taps, and the report to review them
rules/                the word lists and points: edit words here, not in code
  shared.toml         threshold, game words, default tier cutoffs
  teams/DET.toml      the Pistons' team words, set by hand
  teams/<CODE>.toml   the other 29 teams' words, generated
  players.toml        player words set by hand (the Pistons)
  players.generated.toml  everyone else's player words, generated
  rosters.toml        which players are on which team (a snapshot, generated)
  nicknames.csv       every registry nickname and the call made on it (3, 1 or dropped)
  name_calls.csv      every generated name call and why, for review
tools/
  build_rules.py      makes the generated rules files from ESPN data (dev machines only)
  publish_feeds.py    writes the 30 feed records to the owner's account (step 7)
  rescore.py          re-scores saved posts with this checkout's rules: what a change would do
  label_report.py     what the model check takes out of each feed and lets in
  near_misses.py      posts that came one point short of being saved, per team
  pii_scan.sh         the personal-info check
tests/                pytest tests (scoring; database and listener; tiers; games; server; publishing)
accounts.local.example.toml  shape of the private seed/pin/team/block file (fake handles)
feed.env.example      shape of the private feed server settings (fake hostname and DID)
requirements.txt      exact library versions the feed needs
requirements-dev.txt  extra tools for development only (pytest, wordfreq)
deploy/               systemd units for the Pi: listener, feed server, checker, games and tiers timers
  mini-pc/            the model server's unit and setup script, for the mini PC
```

### Setup decisions

| Decision | Choice | Why |
|---|---|---|
| Libraries | A virtual environment (`.venv`) plus `requirements.txt` with exact versions | Keeps this project's libraries separate from the system and other projects (Raspberry Pi OS blocks system-wide `pip install`); the Pi gets exactly what was tested |
| Jetstream library | `websockets`, simple (non-async) mode | Reads as a plain loop: connect, receive, handle |
| Jetstream server | `jetstream2.us-east.bsky.network` (Bluesky's own) | Change it with the `JETSTREAM_URL` environment variable, no code edit |
| Database | Python's built-in `sqlite3`, plain SQL, no ORM | Readable queries; nothing extra to install |
| Word lists | `rules/`, read with Python's built-in `tomllib`: shared rules, one file per team, player words keyed by player | Change words and points without touching code; git shows each change as a readable diff; player words follow a traded player |
| Generated rules | `tools/build_rules.py` writes the 29 other teams' files from ESPN data plus Claude's calls; the Pistons' files are by hand | Re-run after trades or each season; the calls live in the script and in `nicknames.csv`, so each is visible and reviewable |
| How common a word is | `wordfreq` (dev-only, used by the generator, not on the Pi) | Measures how often a name appears in everyday English, so "Antetokounmpo" gets 3 and "Brown" 1; overrides where the number is wrong |
| Matching | Case-insensitive, accents ignored, whole words, trailing 's allowed, each phrase once per post, a shorter phrase inside a longer match doesn't count again (for any team) | Stops "Cade Cunningham" scoring 3 + 2, "cascade" matching "cade", and "Jalen Brunson" giving the Pistons a point for "Jalen" |
| One pattern | All teams' phrases go into one regular expression built as a tree of shared beginnings | About 0.03 ms a post for all 30 teams, so the Pi keeps up easily |
| Text scored | The post's text plus its link card title and description and image alt text; web links in the text are removed first (2026-12-19) | "New column 👇" with a card about the Pistons gets in; "LCA" inside an image link's address doesn't (found from the first night's "show less" taps) |
| Languages | Score posts tagged English or untagged; skip others | Cuts most of the stream cheaply |
| Rosters | Today's rosters from ESPN, saved in the database by `feed/games.py`; the committed `rules/rosters.toml` snapshot is the fallback until the first run | The Pi runs from a git checkout, so it never edits committed files. A traded player's words move the same day; a new signing scores on his full name until the generator is re-run. ESPN's formal names need aliases ("Ronald Holland II" = "Ron Holland"); suffixes like II and Jr. are dropped automatically |
| Games | `feed/games.py`, about 6am and noon Eastern: ESPN's scoreboard from yesterday to a week ahead (9 requests) and the 30 rosters | Before any window opens, and again for changed tipoffs or postponements |
| Which games | Regular season (NBA Cup included), play-in, playoffs. Not preseason or the All-Star Game. Postponed and cancelled games have no windows | |
| Windows | Worked out per team in its own time zone and saved as UTC; a gameday or gametime account counts during either team's windows for the game, and each feed then uses its own team's clock | The Lakers' feed uses Pacific time; the Pistons' feed still Eastern |
| Game tag | `post_teams.game_id`: the team's game, when a post came during its windows | The feed query finds opponent posts by game |
| Feed query | `db.team_feed`, served by `feed/server.py` | Step 4b's "done when" (a test game day) is checked against the real query |
| Replies | In a team's feed only if the thread's first post is saved for that team with 3+ or from a tiered account (owner's call, 2026-12-19) | The app shows a reply's parent above it, so a Pistons reply under a Celtics thread put a Celtics post in the Pistons feed (first night's taps) |
| Tests | pytest, dev-only | Tests read as plain "this post should score 3"; the Pi doesn't need it |
| Teams per post | `post_teams`: one row per team a saved post scored 1+ for (or whose tier let it in), with its score | A team's feed is one simple query; low scores kept for analysis |
| Matched phrases | Their own table, `post_matches` (one row per team and phrase) | Easy SQL for tuning ("which phrase lets in the most posts?") and clean for howardDB |
| Old databases | Refused with a clear message, not migrated | No real data existed before step 4b (decision 7) |
| Deleted posts | Text set to NULL, `deleted_at` set, row kept; the feed will skip it | Respects the author's deletion everywhere; howardDB can see the flag and remove its copy |
| Edited posts | Ignored (Bluesky added editing in Dec 2026) | Rare; a saved post keeps its original text |
| Cursor | Saved about once a minute, and on shutdown (Ctrl+C or systemd's stop signal) | Spares the SD card; a restart picks up where it stopped |
| Resuming | From the saved cursor minus 5 seconds; already-saved posts are skipped (`uri` is the primary key) | The overlap means nothing falls in a gap |
| Reconnecting | Forever, waiting 1, 2, 4... up to 60 seconds between tries | Recovers fast from blips without hammering Jetstream |
| Output | Python's `logging` (timestamps and levels) | Reads cleanly in the Pi's system log |
| Database file | `data/feed.sqlite` by default; set `FEED_DB` to move it | `data/` is ignored by git; the Pi's location is picked in hosting |
| Keeping posts | Forever, for now | Small, and howardDB wants the history |
| Account tiers | Weekly job `feed/tiers.py`, separate from the listener; default cutoffs in `rules/shared.toml`, a team's own in its file | The listener stays simple; a slow or failed weekly run never stops live posts |
| Reloads | The listener re-reads tiers, game windows and rosters from the database every 10 minutes (rebuilding the rules only when rosters change) | Changes take effect without a restart |
| Tier posts | Saved whatever they score or whatever language, marked `via_tier` on that team's `post_teams` row; their real score is kept | Shows later how many would have got in on words alone |
| Accounts checked | At most 3,000 a run, each read once and scored for every team: pins, seeds and team accounts, accounts already in a tier, frequent authors in the database, then accounts followed by (or in starter packs of) 2+ team/writer/gameday accounts | One read per account however many teams it covers; stays well inside Bluesky's limits |
| Seeds, pins, team accounts, blocks | Gitignored `accounts.local.toml`, per team; `accounts.local.example.toml` shows the shape | No account names in the repo |
| Bluesky API | Its public, no-login API, read with Python's built-in `urllib` | Nothing extra to install; no password needed for reading |
| Feed server | Python's built-in `http.server` (`feed/server.py`), no web framework | Three small JSON answers; nothing extra to install |
| Feeds offered | Every team's feed is answered; `describeFeedGenerator` lists the published ones (`FEED_PUBLISHED`, default all 30) | All 30 go live at launch; one feed can be pulled from the list without a code change |
| Feed names | Hand-set in `server.FEED_NAMES`: the full team name (`detroit-pistons`, `miami-heat`) where it fits in 15 characters, a common short form otherwise (`la-lakers`, `okc-thunder`, `pdx-blazers`, `mn-timberwolves`) | The name is the end of the feed's link and can't change once published. Bluesky's spec allows 512 characters, and no shorter limit was found in its app or server code (checked 2026-12-19); another feed project reports a 15-character limit, so every name fits 15 anyway, and shorter names read better. The title people see can be the full name |
| Pages | 30 posts by default, at most 100; no age limit | The usual feed page size |
| Page cursor | The last post's `seen_at` plus its link (`<seen_at>\|<uri>`) | Two posts can arrive in the same instant; the link breaks the tie, so paging never skips or repeats one |
| Server settings | Gitignored `feed.env` (`FEED_HOSTNAME`, `FEED_PUBLISHER_DID`, `FEED_PORT`, `FEED_PUBLISHED`, `FEED_DB`); `feed.env.example` shows the shape. Environment variables win over the file | Keeps the hostname and the owner's DID out of the repo; on the Pi the server reads it itself (`FEED_SETTINGS`), so the units' `FEED_DB` wins |
| Where it listens | `127.0.0.1`, port 3000 | Only the Pi itself can reach it; Tailscale Funnel passes public requests in (step 7) |
| Database access | Read-only (SQLite `mode=ro`); the server won't start until the listener has made the file | A bug or odd request to the public server can't change any data; only the listener writes |
| Viewers | The viewer's login token, which Bluesky sends with each request, isn't read or logged | Nothing is known or stored about who reads the feeds. No personalized feeds (not planned) |
| Filtering | None in the server yet: it serves what the listener saved | Bluesky's own moderation applies to every feed; the moderation plan (after launch, owner's call 2026-12-19) adds ours |
| Publishing | `tools/publish_feeds.py`, run from the desktop: dry run by default, `--apply` writes, `--only` and `--remove` per team; signs in with an app password in the desktop's `.env` | The password never sits on the public-facing Pi; re-running updates records in place |
| Feed titles | The plain team name, "Detroit Pistons" (owner's call, 2026-12-19); all fit Bluesky's 24-character cap | The feeds cover all of a team's posting, not just games, so no "Live". A title can be changed any time (edit `TITLES` in the script, re-run with `--apply`); only the feed name in the link is permanent |
| Feed descriptions | One template for all 30 (owner's wording, 2026-12-19): "Posts about the Pistons from fans, writers and the team, all in one place. On game nights it opens up to the whole conversation, opposing fans included, from an hour before tipoff." then "Not affiliated with the NBA or the Pistons." | Plain words for readers; thirty feeds named after real teams must not look official |
| Avatars | None at launch; no team logos | Logos are trademarked and would look official |
| Show more / less | On (`acceptsInteractions`, owner's call 2026-12-19). The server keeps each "Show more / Show less like this" tap (when, which feed, which post, more or less) in its own `feedback.sqlite`; other interaction events are ignored. Each served post carries its team as `feedContext`, so a tap says which feed it came from | Readers can flag posts with Bluesky's built-in menu, for the moderation review. Who tapped isn't kept, and nothing acts on taps automatically. A separate file keeps the main database read-only for the server |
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

The weekly tier job (on the Pi a systemd timer will run it Sundays around 4am). Before the
first run, list a few starting accounts in `accounts.local.toml`:

```sh
cp accounts.local.example.toml accounts.local.toml   # then put real handles in it
.venv/bin/python -m feed.tiers
```

The games job (on the Pi a systemd timer will run it about 6am and noon Eastern):

```sh
.venv/bin/python -m feed.games
```

The feed server (on the Pi a systemd service will run it). Before the first run, copy the
settings file and fill in the hostname and your DID:

```sh
cp feed.env.example feed.env   # then put the real hostname and your DID in it
.venv/bin/python -m feed.server
```

To try it from the Pi itself (it only listens there), ask for a page of the Pistons feed,
with your DID in place of `<DID>`:

```sh
curl 'http://127.0.0.1:3000/xrpc/app.bsky.feed.getFeedSkeleton?limit=5&feed=at://<DID>/app.bsky.feed.generator/detroit-pistons'
```

The answer is a list of post links; Bluesky's app fetches the posts themselves.

After pulling changes that touch `requirements.txt`, run the `pip install` line again.

To rebuild the 29 generated teams' rules from ESPN (development machines only; after trades,
or with the nickname registry each season), then review the diff before committing:

```sh
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python tools/build_rules.py
git diff rules/
```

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
- Fan replies: 46 of 350 pass on words alone.

### Checks of the database (2026-12-18)

- 26 tests pass, including saving, replays saved once, deletes, ignored edits and the cursor.
- Live run: stopped and restarted; the second run resumed from the exact moment the first
  stopped. The database is in WAL mode.

### Checks of the account tiers (2026-12-19)

- 46 tests pass, using made-up accounts and a fake Bluesky API: the cutoffs, moving up
  right away, moving down after two runs, quiet accounts kept 90 days, pins and blocks,
  finding accounts through shared follows, and writer posts saved whatever they score.
- Real run (scratch database, not committed): 274 accounts checked in a few minutes, no
  errors. Result: 3 writers, 8 gameday, 5 gametime; the shares match the December
  analysis. 226 accounts found through shared follows; none qualified yet.

### Checks of the game windows (2026-12-19, step 4b part 2)

- 82 tests pass, with ESPN faked: each team's windows on its own clock, late tipoffs past
  midnight, postponements, preseason and All-Star skipped, last good data kept when ESPN
  fails or sends an odd roster, traded players' words moving with the roster, and a made-up
  Pistons-Lakers game day where both fan bases get in at the right times (the Lakers only
  at gametime in the Pistons feed; the Lakers' own feed on Pacific time).
- Real run against ESPN (scratch database): 62 games and all 30 rosters in about 10
  seconds; the Pistons' windows matched their schedule (Cavaliers tonight, at Boston
  Sunday). The listener then ran with them, saving posts for several teams.

### Checks of all-team matching (2026-12-19, step 4b part 1)

- 64 tests pass: the 7 hand-scored posts and every Pistons rule as before, plus other
  teams' words, game words needing a team signal, cities, everyday team names, accents,
  longer matches winning across teams, link cards and alt text, posts linked to every
  team they mention, team accounts, a tier per team, per-team cutoffs and the old-database
  refusal.
- Speed: about 0.03 ms to score a post for all 30 teams (1,775 phrases).
- 37,052 random Bluesky posts from Dec 2026: **0** reach 3 for the Pistons. 521 hits reach 3
  for some team; reading the top ones per team, nearly all are real NBA posts (that week's
  trade, game finals, fans). The few misses: an actor and an NFL kicker sharing a player's
  name (the kicker's surname is now 1), a road name, dinosaurs ("raptors") and a dog-breed
  hashtag (`#Cavs`). Left as they are for now; each team's words are reviewed in step 8.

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
- **Names (settled 2026-12-19, replacing `social` / `pistons_listener`), following
  howardDB's `brz_<source>__<dataset>` pattern:** domain **`bluesky`** (schema
  `bronze_bluesky`, organized by topic), topic (howardDB's source level) **`nba_feed`**.
  Other Bluesky topics later sit beside it in the same schema. Bluesky data meets `nba`
  data (and any other domain) in gold. howardDB's own plan still lists a single `social`
  domain; update it there.

  | Feed table | Raw files | Bronze model |
  |---|---|---|
  | posts | `domain=bluesky/source=nba_feed/dataset=posts` | `bronze_bluesky.brz_nba_feed__posts` |
  | post_matches (phrases matched) | `…/dataset=post_matches` | `brz_nba_feed__post_matches` |
  | post-and-team links (step 4b) | `…/dataset=post_teams` | `brz_nba_feed__post_teams` |
  | accounts (tiers per team), **weekly snapshot** so tier history is kept | `…/dataset=accounts/fetched_at=…` | `brz_nba_feed__accounts` |
  | tier_changes (already a history) | `…/dataset=tier_changes` | `brz_nba_feed__tier_changes` |

  Not copied: `state` (the listener's cursor) and the ESPN games and rosters, which
  howardDB fetches from ESPN itself into its `nba` domain. The `accounts` table holds
  handles, which is fine: names stay out of the repos, not the databases.
- Deleted posts: the feed sets `text` to NULL and fills `deleted_at`. Open: how howardDB's
  ingest carries that through, since its raw layer keeps data as fetched.

## All-team matching (settled 2026-12-19)

The engine scores every post for all 30 teams from the start. All 30 feeds are published at
launch (changed 2026-12-19, step 5; first planned as the Pistons alone, the rest in step 8),
and a general NBA feed comes in step 8.
These decisions **replace the Pistons-only parts** of the sections below. Step 4b built
them (see Code). **The point values in them are the 2026-12-19 originals:** the 5-point scale
("Scoring since 2026-12-19") moved most of them up a step, so the "Now" notes below give
today's numbers. The rest of each decision stands.

1. **Game words need a team signal.** Shared game words (halftime, rebounds...) count only
   toward a team the post already has a point for. "halftime rebounds buzzer" alone is no
   team's post.
2. **Opponent posts are the opponent's own score.** No separate opponent points table: on a
   Pistons game day, the Pistons feed also takes posts scoring 3+ for the opponent, using
   that team's own word list, **during the gametime window** (changed 2026-12-19 from the
   gameday window: the opponent's side comes in around the game itself, not all day).
3. **City alone is 1 point** for every team, except cities two teams share (LA, New York),
   which score 0 alone.
4. **Team names:** clean names score 3 alone ("Celtics", like "Pistons"); team names that
   are everyday words (Heat, Magic, Jazz, Thunder, Suns, Kings, Nets, Spurs, Hawks...) score
   1 alone and 3 with their city ("Miami Heat"); judged by Claude (see 11).
   *Now: distinctive names 4 alone ("Celtics"), everyday names with their city 5.*
5. **Opponent accounts on game days:** the opponent's team accounts and all its tiers
   (writer, gameday, gametime) are in for the **gametime window** only (changed 2026-12-19
   from the gameday window). Pistons tiers as before.
6. **howardDB names:** see howardDB integration (`bronze_bluesky`, topic `nba_feed`),
   with a team column (nothing was built with the old names).
7. **Build plan:** steps 2, 3 and 4a are reworked together as step 4b part 1 (all-team
   scoring, a clean new schema with posts linked to teams, per-team tiers); part 2 is ESPN
   schedules and rosters for all 30 teams and the game windows. No real data exists yet, so
   the schema is replaced rather than migrated.
8. **Per-team tier cutoffs:** every team starts at the Pistons cutoffs (50 / 25 / 10%).
   After a 1-2 week warm-up the tier job writes a calibration report per team (how many
   accounts at each share, natural gaps, tier sizes; no names in the repo), and the owner
   sets each team's cutoffs in its rules file. Reviewed yearly with the nickname registry.
   No fully automatic cutoffs: they would invent writers for teams that have none.

9. **Team hashtags score 3.** Generated from ESPN team data (`#Celtics`, `#BostonCeltics`)
   plus each team's slogan hashtags (`#DubNation`, `#HeatCulture`...). Claude judges the
   non-Pistons slogans with the nickname test; the owner reviews the Pistons ones.
   *Now: team hashtags score 5, enough to get in alone.*
10. **Team accounts are auto-in** (a `team` tier per team, whatever the share numbers say,
   since they often post images with little text): official team accounts, and unofficial
   copies or mirrors of them, **unless their posts are irrelevant**. A copy counts if it
   posted in the last 30 days and most of its posts that have text score at least 1 for
   its team (image-only posts don't count against it). In its own team's feed always; in
   the Pistons feed during the gametime window when that team is the opponent, like an
   opponent writer. Found with Bluesky's search plus each team's own domain; handles live
   in the gitignored `accounts.local.toml`, never the repo. The league's own verified
   account goes to the general NBA feed (step 8). Checked Dec 2026: the NBA's account
   exists; the official Pistons, Celtics, Lakers and Heat accounts don't, but copies do.
11. **Judging words for other teams:** Claude decides non-Pistons nicknames, team names and
   slogan hashtags by one test, how many other meanings the word has (3 if it means only
   that player or team, 1 if common elsewhere: "Joker", "The King", "Heat"). The owner
   reviews Pistons words only.

12. **Other teams' first and last names** (the Pistons list stays as the owner set it):
   last names that mean only that player score 3 (Antetokounmpo, Wembanyama, Jokić);
   common last names score 1 (Brown, Smith, Green); first names score 1 only when uncommon
   (Giannis, Luka), otherwise nothing. Full names stay 3.
   *Now: full names score 5; a distinctive last or first name (Antetokounmpo, Ausar) 3;
   a common one 1 and held when it has no 2+ word with it.*
13. **Coaches and arenas** for every team: head coaches from ESPN (full name 3, last name
   judged like players); arena names by the same test (a unique name like "Crypto.com
   Arena" 3, a generic one 1).
   *Now: every arena is 1 (concerts, hockey).*
14. **Text beyond the post body is scored too:** a link card's title and description and
   images' alt text count as part of the post (each phrase still once), so "New column 👇"
   with a card titled "Pistons' bench woes" gets in, and so do described images.

**Pistons list additions (approved 2026-12-19, from re-checking it against the Dec 2026
posts; nothing removed; go into the Pistons rules file in step 4b):**

| Points | Words |
|---|---|
| 3 | Harkless, Onyenso, "Little Ceasars Arena" (the team's own misspelling) |
| 2 | Cunningham (137 uses alone, nearly always Cade) |
| 1 | Green, Prince, Smith, Jones, Lanier, Duncan, Javonte, Taurean, Ugonna, JC (John Collins), DJ (Daniss Jenkins), Langdon (GM), Gores (owner) |
| 1, game words for every team | PTS, REB, AST (box-score lines) |

Player names are roster words, so they switch off if the player leaves. Not added: "AT"
for Ausar (matching ignores capitals, so it would match "at").

**Pistons nicknames from the first registry import (approved 2026-12-19),** roster
nicknames, so each switches off if the player leaves:

| Points | Nicknames |
|---|---|
| 3 | Cade Icewood, Strokin' Joe, Dunkin' Deacon, K'Von, Headband Huerter |
| 1 | MotorCade, Smooth Operator, Zai, The Baptist, Red Mamba, Jimmy Neutron, Dunc |
| Kept | BBall Paul 3 (permanent), Red Velvet 1, Woo 1, JC 1 |
| Dropped | Deuce (shared with other players), Sheen, Alley (everyday words), EJ (initials) |

No new Pistons hashtags: `#DetroitPistons`, `#DetroitBasketball` and `#Pistons` are the ones
used.

Unchanged: Jetstream and the cursor, whole-word matching, the threshold of 3, English only,
deletes and edits, tiers moving up fast and down slowly, the 90-day rule, no names in the
repo.

## Scoring since 2026-12-19 (the 5-point scale)

Set after the first day: too much got in, and the owner's "Show less" taps showed why.
**Where the points in the sections above and below differ, this section and `rules/` win.**

| Who posted it | Needs |
|---|---|
| Team account or writer | Always in |
| Any account with a tier for the team | 3 points (`threshold`), or auto-in during its window |
| Everyone else | 5 points (`open_threshold`) |

| Points | What | Examples |
|---|---|---|
| 5 | Full names, team hashtags, city + everyday team name | Ron Holland, #Pistons, Miami Heat |
| 4 | Distinctive team name | Pistons, Celtics |
| 3 | Distinctive last or first name | Ausar, Huerter, Bickerstaff |
| 2 | Likely, but ambiguous | Cade, Duren, JB |
| 1 | Weak | Detroit, Green, every arena (concerts, hockey), game words |

A post is **held below 3**, whatever it adds up to, when it is:

- **weak:** no 2+ word, only common names and game words ("Paul", "Prince", "Smith");
- **crowded:** two or more other teams have over half this team's points. A game keeps both
  teams and a recap its subject; a list of everyone's scores belongs to no one;
- **selling:** a shop link, #ad, a price with cents, or a price next to a word like "jersey"
  or "auction" (`[selling]` in `rules/shared.toml`).

Words inside links don't count, and only the first 500 characters of link card and alt text
are scored. The two thresholds are applied when the feed is served, using the account's
tier at that moment, so they work on posts already saved. Points and holds are worked out
when a post is saved, so older posts keep their old scores.

On the first day's 5,409 undeleted posts (before the reply rule): the Pistons feed went from 250 posts to 86
for accounts without a tier, all teams from 7,328 to 4,030, and none of the tapped posts
still saved reached 5. Known costs: "Jordan vs. the Pistons" needs a tier to get in.

## The model check

Built 2026-12-19, on trial. Word lists can't tell the Sydney Sixers from the 76ers, so a
small language model reads each post the word rules pick (3+ points) and labels it:

| Label | Meaning | In the feed |
|---|---|---|
| `main` | mostly about the team, its players, coach or fans | yes |
| `shared` | a game, trade or rivalry between the team and another | yes |
| `passing` | mostly about something else | no |
| `roundup` | many teams or sports | no |
| `ad` | selling or promoting | no |
| `other` | not about the team at all | no |

- **Points still pick the candidates.** They drop over 99% of posts before the model sees
  anything; it couldn't keep up with all of Bluesky.
- **A label replaces the points** for strangers and known accounts alike: a 3-point post
  labelled `main` gets in, a 9-point one labelled `other` doesn't. What a tier lets in
  stays in, and a team's own accounts and writers aren't checked at all.
- **No label yet, or the model is down: points decide**, as before. A new post can show for
  a few seconds before its label takes it out.
- **Only new posts are checked**, up to an hour old (owner's call, 2026-12-20). Older posts
  without a label stay on their points.
- **The switch** is `FEED_USE_LABELS` in `feed.env`. Off, labels are still saved (table
  `post_labels`), so `tools/label_report.py` can show what they would change.
- Player personal news counts as about the team (owner's call, 2026-12-19).

The model is Qwen 3.5 4B, run by Ollama on the mini PC's processor, so no post leaves the
owner's machines and there's nothing to pay per post. The Pi's `feed/checker.py` asks it
over Tailscale; the model server accepts connections only from the Pi and itself.

**Tested 2026-12-19** on 1,000 saved posts, labelled by Claude before seeing any model's
answers, so the numbers are only as good as those calls. The prompt and model were chosen on
the first half; the second half was kept unseen for the final score. Random posts scoring 3+
with a clear answer:

| | Good posts kept | Wrong posts let in | Share of the feed that's wrong |
|---|---|---|---|
| First half: points 5+ | 193 of 215 | 29 of 96 | 13% |
| First half: Ministral 3 3B | 204 | 39 | 16% |
| First half: Gemma 4 e4b | 187 | 10 | 5% |
| First half: Qwen 3.5 4B | 203 | 17 | 8% |
| **Unseen half: points 5+** | 216 of 239 | 31 of 76 | 13% |
| **Unseen half: Qwen 3.5 4B** | 226 | 14 | 6% |

- Qwen takes about 3 seconds a post on the mini PC; all 30 teams need about 6,000 checks a
  day. A busy game night hasn't been measured yet.
- Telling the model which words matched didn't help Qwen (200 good kept, 18 wrong let in), so
  it isn't told.
- The exact label is often off (`main` and `shared` get mixed up); in or out is what's reliable.
- What it still gets wrong: some score roundups and prop bets get in, and some posts about
  players' personal lives are left out.

### The 9-day trial (2026-12-20 to 28)

Three days per model on the live feeds, then one review of all nine days (owner's plan):

| Days | Model |
|---|---|
| Dec 20-22 | `qwen3.5:4b` |
| Dec 23-25 | `gemma4:e4b` |
| Dec 26-28 | `ministral-3:3b` |
| Dec 29 | review |

The prompt, words and points stay as they are until the review, so the model is the only
thing that changes. To swap, on the Pi:

```sh
sudo sed -i 's/^FEED_MODEL=.*/FEED_MODEL=gemma4:e4b/' /etc/nba-live-feeds/feed.env
sudo systemctl restart nba-feed-checker
```

`post_labels` records which model made each label. At the review:

- **Good posts left out** come first: read what each model labelled `passing`, `roundup`, `ad`
  or `other`. Posts under 3 points aren't saved, so ones the words missed can't be reviewed.
- **Wrong posts let in:** the "Show less" taps and a read-through.
- **The same posts for all three:** the days differ (Gemma gets the Christmas games), so also
  run one sample from the nine days through every model.
- **Then tune.** A post that never reached the model needs a word or points change; one the
  model got wrong needs a prompt change. One change at a time, checked on the labelled posts
  first. A first candidate: opinions that compare the team with another were labelled `passing`
  ("These Lakers remind me of the 2024 Mavs").

### Near misses

Built 2026-12-20, to find good posts the word rules never pass to the model. A post with only
1-point words is capped at 2 whatever else it says, so "Blazers win!" isn't saved in `posts`.
The listener now keeps such posts in their own table, `near_misses`: exactly one point short
for a team, with at least one word from that team's file, not an ad, and not already saved
for another team. The feeds and the model check never read it, and a deleted post loses its
text there too. Expect up to about 12,000 rows (some 10 MB) a day.

Why not everything under 3: a replay of four 10-minute slices (2026-12-19, morning and game
night) had 35-41 team checks a minute scoring 2 and 268-374 scoring 1, and the model manages
about 28. With a team word, the 2s were 8-9 a minute. In a read-through about 4 of 45 of those
were good, and none of 25 without a team word. Most of the rest only named the city, so the
idea to test at the review is letting in near misses with the team's nickname. In 10 minutes
of the same night that was 22 checks, 14 of them clearly good (half of those about one
Bucks story).

### Setting it up

On the mini PC, from a folder holding Ollama's `bin/` and `lib/` and one holding its models:

```sh
sudo bash deploy/mini-pc/setup_model.sh OLLAMA_FOLDER MODELS_FOLDER PI_TAILSCALE_ADDRESS
```

On the Pi, add `FEED_MODEL_URL` and `FEED_USE_LABELS` to `feed.env` (see
`feed.env.example`), update as in "On the Pi", then:

```sh
sudo systemctl enable --now nba-feed-checker
```

Checking on it, and turning it off (set `FEED_USE_LABELS=off`, then restart the server):

```sh
journalctl -u nba-feed-checker -n 20
cd /opt/nba-live-feeds && sudo -u nbafeed env FEED_DB=/var/lib/nba-live-feeds/feed.sqlite \
  .venv/bin/python tools/label_report.py --team DET
```

## Matching rules

A post is in the feed if **either**:

- its author is in an **account tier** that is auto-in right now (see "Account tiers"), or
- it scores enough points: **5**, or **3** from an account with a tier for the team (see
  "Scoring since 2026-12-19"). Replies are scored the same way as top-level posts.

The approach is generous first: let things in, then tighten any rule that pollutes the feed.

### Pistons signals (always active)

Points on the 5-point scale, as in `rules/teams/DET.toml` and `rules/players.toml` (which
are what the code uses). A post needs 5 from anyone, or 3 from an account with a Pistons
tier, and the holds apply (see "Scoring since 2026-12-19").

| Signal | Points | Notes |
|---|---|---|
| Players' full names, #Pistons, #DetroitPistons, #DetroitBasketball, Trajan Langdon, bball paul | 5 | Enough alone |
| Pistons, Detroit basketball, Deeetroit | 4 | Enough from a tiered account; one short for anyone else. "Piston" is gone (engines, brake kits) |
| Ausar, Huerter, Bickerstaff | 3 | Distinctive names |
| Cade, Duren, JB, Motor City Cruise, Specter | 2 | Likely but ambiguous |
| Detroit, LCA / Little Caesars Arena, common names, game words | 1 | The arena is also the Red Wings' and every concert's. Game words only add to a team the post already has a point for |

The other teams' rules work the same way (All-team matching).

### Three kinds of word lists

| List | Example | Maintained by | Turns off when |
|---|---|---|---|
| Player words (names) | Kevin Huerter, Duren | Roster data (`rosters.toml`) plus `players.toml` | Player leaves the team (they move with a traded player) |
| Player nicknames | Woo → Javonte Green (1), Red Velvet → Kevin Huerter (1) | Owner (`players.toml`) | Player leaves the team (they move with a traded player) |
| Team words, including permanent | Pistons, LCA, bball paul (3) | Owner (`teams/DET.toml`) | Owner removes it |

Settled: **bball paul = 3, permanent** (stays even if Paul Reed leaves). **Woo = 1** and
**Red Velvet = 1**, roster nicknames (both words have common other meanings).

**Nickname registry (settled 2026-12-19): once a season, at the end of the regular season.**
A one-time read of Basketball Reference's nicknames list, never a fetch the Pi repeats:
it isn't an official data feed, it limits automated requests, and nicknames change
slowly. Each time:

1. Keep only nicknames of players on current rosters.
2. Suggest points: 3 for nicknames unique to the player, 1 for everyday words ("Joker"),
   dropped for old or media-only ones fans don't post.
3. The owner approves the list; approved nicknames go into the rules as roster nicknames,
   so they switch off when a player leaves the team.

New nicknames between registries can come from the trend analysis (see Later).

### Word analysis (Dec 2026)

Compared 2,758 Pistons-group posts (8 creators' posts this season + 350 fan replies) with
28,800 random English posts from Jetstream. "Pistons" appeared in 516 group posts and
0 random ones. Hand-scored samples agreed with these tiers. **Settled for v1 (the
original 3/2/1 tiers, kept as the record of the analysis; the points now are on the
5-point scale, and "pistons", "lca" and "holland" were tightened after launch night):**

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

### Account tiers (settled; replaces the fixed creator list)

No hand-kept creator list. A **weekly job** re-sorts accounts by their last 30 days of
posts, scored with the feed's own rules:

| Tier | Rule (last 30 days) | Auto-in |
|---|---|---|
| **Team** | Listed team accounts (and copies), unless their posts are irrelevant | Always |
| **Writer** | 50%+ of posts score as Pistons, and at least 5 Pistons posts | Always |
| **Gameday** | 25-50%, and at least 10 Pistons posts | Gameday window |
| **Gametime** | 10-25%, and at least 10 Pistons posts | Gametime window |
| **Regular** (2026-12-19) | 3%+ and at least 5 solid Pistons posts (5+ points), and 30%+ of its solid NBA posts are about the Pistons | Never, but its posts need 3 points, not 5 |
| Everyone else | below that | Words only |

Since step 4b part 1 these are worked out per team: one account can be a Pistons writer and
a gametime account for another team. The cutoffs above are every team's starting point.

- Why these cutoffs (Dec 2026 data, words-only shares): real beat writers 52-100%;
  Pistons creators 29-36%; the most dedicated fans 33-40%; regular fan posters 13-25%;
  national NBA writers 2-6%. Nobody but beat writers reached 50%.
- **Finding accounts:** authors of posts the listener saved (anyone who keeps posting about
  the Pistons shows up in the database), accounts the top tiers follow, and Pistons
  starter packs.
- **Up quickly, down slowly:** promoted on the next weekly run; demoted only after two runs
  in a row below the line.
- **Quiet isn't demoted:** an account with no posts keeps its tier for up to 90 days (the
  offseason), then drops off.
- **Weekly report:** a log of who moved up or down.
- **Optional overrides:** `pin` and `block` lists in the gitignored `accounts.local.toml`,
  empty unless needed.
- Accounts are stored by DID (handles can change).
- Starting point: the 8 accounts chosen in Dec 2026 (3 of them inactive for a month) plus
  the scan of 331 nearby accounts, listed in `accounts.local.toml`.
- **No account names in the repo.** Who is in which tier lives in the database and in
  analysis done outside the repo; the repo holds only the decisions and percentages.
- Team and writer accounts are always auto-in; gameday and gametime accounts during their
  team's game windows (see Game windows).

### Game windows (settled; built in step 4b part 2)

Two windows, in each team's own local time (the Pistons': Eastern):

| Window | When | What turns on |
|---|---|---|
| **Gameday** | 8am to midnight on a game day | The team's gameday accounts |
| **Gametime** | 1 hour before tipoff, for 6 hours | Everything from gameday, plus the team's gametime accounts, and the opponent's side: its 3+ posts and its team, writer, gameday and gametime accounts |

A late tipoff's gametime keeps going past midnight until its 6 hours are up; a post counts
as in the gameday window if it's in either. Opposing fans' posts are allowed in: during
gametime a team's feed takes posts scoring 3+ **for the opponent, using the opponent's own
words** (All-team matching, decision 2), so the opponent's side arrives around the game
itself rather than all day. Writers' and team accounts' posts are in every day.

**Data source (settled): ESPN's public JSON** for the schedule, tipoff times and rosters.
No key needed, but it's unofficial and can change without notice, so: **if a fetch fails,
keep the last good data** and log a warning. `feed/games.py` reads the scoreboard from
yesterday to a week ahead and all 30 rosters about 6am and noon Eastern, before any
gameday window opens. Traded players' words move to their new team the same day.

## Open items

- How howardDB's ingest carries deletions through (see howardDB integration).
- **Moderation plan, to be designed in its own session** (after launch, owner's call
  2026-12-19; Bluesky's own moderation covers the feeds until then), after the first
  week of saved posts (about 2026-12-26), so it starts from real examples. Starting points
  from the 19 Dec discussion, not decisions: no general swearing filter (negative fan
  sentiment stays); egregious posts (slurs, harassment, spam) kept for analysis but not
  served; a private hide list for the owner. **Requirement:** people can flag posts back
  using Bluesky's built-in features, to feed the owner's review. To work out: Bluesky's
  "Report" goes to Bluesky's moderators (or a labeler the reporter subscribes to), not to
  the feed, while "Show more / Show less like this" does reach the feed. Those taps are
  collected from launch (`feed/feedback.py`, see "Going live") and are the plan's starting
  data.

- The per-team calibration report (decision 8): not built yet; it's only useful after the
  1-2 week warm-up of real data (the listener has run on the Pi since 2026-12-19), so
  early January.
- **More known accounts:** in a rehearsal of the first tier run (2026-12-19, one day of
  saved posts) 5 accounts earned a Pistons tier, plus 2 regulars, so the open threshold
  still decides most posts. The job finds more accounts as saved posts build up. A plain
  5% cutoff for regulars was tried and dropped: it found league-wide bots, not fans.
- **The model check** is on trial (see "The model check"). To test: a plain yes/no answer
  instead of labels, which could be quicker.
- Names other sports share still get in with one game word: Sydney Sixers (cricket),
  college teams called Lakers.
- Keeping accounts out of the feeds: `block` in `accounts.local.toml` only removes an
  account from tiers; its posts still get in on words. Whether to add a feed-level block
  is part of the moderation plan (owner, 2026-12-19: national reporters who weigh in on a
  team should stay in, so not decided yet).
- Team accounts: find each team's official account and copies (Bluesky search plus the
  team's own domain) and list them in `accounts.local.toml`.
- **Near misses for howardDB's sentiment analysis (not decided):** the `near_misses` table
  (see "Near misses") holds part of the fan mood the feeds leave out: posts one point
  short with a team word. All posts scoring 1-2 would be about 400 a minute, nearly all
  about something else. To decide: whether howardDB copies the table into bronze beside
  `posts`, and whether it needs more than these.

## After launch

- **One-month review, about 2027-01-19:** how the feeds are working; tune the rules (junk
  getting in, good posts missing).
- **Launch post (2026-12-19):** one general post from the owner's account announcing all
  30 feeds, with the Pistons feed attached as a card and pinned to the profile.
- **Per-team announcement posts (tabled 2026-12-19, not decided):** one post per team feed from the
  owner's account. Draft: a short post (under 300 characters) with the feed as a card,
  the team's hashtags from its rules file (not @-mentions), wording varied a little per
  team. Idea for automating it: a script on the Pi posts each team's announcement about 2
  hours before its next game, using the games table, so all 30 go out within about a
  week; signs in with the app password in `.env`, records what it posted, and shows a dry
  run of all 30 for approval first. After the moderation plan.
- **Share the repo (decided 2026-12-19: after the first week, not in feed descriptions).**
  A link in the owner's Bluesky bio or the announcement posts. First: a short "How these
  feeds pick posts" intro at the top of this README, a license if others should reuse
  the code (MIT is the usual simple one; none means look but don't reuse), and decide
  whether Issues stay on.

## Step 8: the general NBA feed and each team's review

Decided 2026-12-19 (and why the repo is named nba-live-feeds): the first thing after launch
was expanding to all 30 teams, one feed each. That moved into the launch itself, since the
engine already covers them: one listener, one feed server with 30 feed records, one rules
file per team, ESPN rosters and schedules for every team. What's left (details decided
when we get there):

- **Per-team checks.** The 5-point scale already handles everyday-word team names (Heat,
  Magic, Thunder, Jazz, Suns, Kings, Nets: they need their city to reach 5). What's left:
  shared cities (LA, New York), names other sports share (Sydney Sixers, college
  "Lakers"; see "Open items"), and the random-post check the Pistons rules passed, run for
  each team. The model check and the 9-day trial's review (2026-12-29) come first.
- **Shared account checks.** The weekly tier job reads each account once and scores it for
  every team, so national writers aren't fetched 30 times; spread over the night to stay
  well inside Bluesky's public API limits.
- **A general NBA feed too** (decided 2026-12-19), covering national reporting as well as
  every team. National writers score low for any one team but high for the league, so this
  feed gets its own league-wide tier: share = posts about any team (plus league words to be
  decided, like trades and the draft), with its own cutoffs set from a calibration report.

- **Posts about many teams go to the NBA feed instead** (owner's idea, 2026-12-19, not
  decided): a post reaching 3 for more than N teams (a roundup, a scores list, a stats
  bot) leaves the team feeds and goes to the general NBA feed. N is at least 2, since a
  game post names both teams; 3 or 4 is the likely cut, set from the Pi's data (how many
  saved posts reach 3 for 1, 2, 3, 4+ teams). A tiered account's post stays in its team's
  feed regardless (owner's call, 2026-12-19: a Pistons beat writer's league roundup stays
  in the Pistons feed); the cap applies only to posts that get in on words.
  **The hard case (owner, 2026-12-19), to dive into with data:** a post can name many
  teams and players while being about one team ("Pistons trade targets: X from Atlanta,
  Y from Utah..."). So the test is focus, not just a count: a post with one clear main
  team stays in that team's feed; a post spread evenly over many teams, with no main
  team, goes to the NBA feed. That second kind is also a good way to find what belongs
  in the NBA feed. Measures to compare on hand-labeled saved posts: the main team's
  share of all team points, its margin over the next team, whether the team's own name
  (not just players) is there, and how many times each team is mentioned (the score
  counts each phrase once, so repeats would be a separate count).

So step 8 is the general NBA feed plus reviewing each team's words and cutoffs now that
they're live: the other 29 teams' false-positive check (Raptors the dinosaurs, Cavs the
dog breed) and their team accounts.

## Later (not v1)

- Occasional trend analysis: compare words in the feed's posts against a random sample of
  Bluesky posts (the same lift method as the Dec 2026 analysis) to spot new nicknames,
  hashtags and slang. Output is a list of suggestions for the owner to approve, not
  automatic rule changes.

- Feed interactions: the "Show more / Show less" taps are collected from launch;
  later, use them to tune the rules automatically or per reader, if that ever seems worth it.

- **NFL feeds** (owner's idea, 2026-12-19; after the NBA tuning settles): one feed per
  NFL team on the same engine. Preferred shape: make this repo multi-league
  (`rules/nba/`, `rules/nfl/`, a league setting in the games job) rather than a copy, so
  one listener scores both leagues and one feed server serves every feed (names like
  `detroit-lions` don't clash with the NBA's). NFL-specific: 32 teams and time zones,
  ESPN's `football/nfl` endpoints, weekly schedules, a shorter gametime window (games run
  about 3.5 hours), football game words (touchdown, interception, field goal, sack...),
  and word lists that are harder than the NBA's: 53-man rosters plus practice squads,
  and team names that are everyday words or shared with other sports (Lions, Eagles,
  Giants, Jets, Cardinals, Panthers). The NBA lessons (like "pistons" and "holland")
  carry straight over. Realistic start: the offseason, to launch in September. Not
  college football (owner's call).

- Data dictionary: a description for every table and column the feed keeps, written once
  and reused by howardDB's bronze models (howardDB's rule: every column gets a
  description).

## Hosting plan

Raspberry Pi 4, own system user, systemd services, public HTTPS via Tailscale Funnel.
Admin over Tailscale (SSH via the Tailscale web console from the phone). The repo is
public, so the Pi deploys with a plain `git clone` / `git pull` (no key needed).

### On the Pi

Set up 2026-12-19. The Pi's clock is UTC; the timers name `America/New_York`, so they run
on Eastern time whatever the clock says.

| What | Where | Owner |
|---|---|---|
| Code and venv | `/opt/nba-live-feeds` (a clone of this repo) | your login, so `git pull` needs no sudo; the services only read it |
| Settings (`feed.env`, `accounts.local.toml`) | `/etc/nba-live-feeds/` | root, group `nbafeed`, mode 750 (files 640) |
| Database | `/var/lib/nba-live-feeds/feed.sqlite` | `nbafeed` (systemd creates the folder) |
| Feedback (show more / less) | `/var/lib/nba-live-feeds/feedback.sqlite` | `nbafeed`; only the feed server writes it |
| Units | `/etc/systemd/system/nba-feed-*` (copies of `deploy/`) | root |

The units run as the system user `nbafeed` (no login), with the system and home folders
read-only to them. Both settings files are optional except that the feed server needs
`feed.env`; the tier job finds accounts on its own from saved posts and follows, and
`accounts.local.toml` is only for pins, blocks and team accounts.

| Unit | Runs |
|---|---|
| `nba-feed-listener.service` | always; restarts on failure |
| `nba-feed-server.service` | always (since 2026-12-19); needs `feed.env` |
| `nba-feed-checker.service` | always, once the model check is set up; needs `FEED_MODEL_URL` in `feed.env` |
| `nba-feed-games.timer` | the games job, 6am and noon Eastern (up to 5 minutes late) |
| `nba-feed-tiers.timer` | the tier job, Sundays 4am Eastern (up to 15 minutes late) |

A timer that missed its time while the Pi was off runs at the next boot.

Logs are kept across reboots (2026-12-19): Raspberry Pi OS keeps the journal in memory only
(`40-rpi-volatile-storage.conf`), so `/etc/systemd/journald.conf.d/50-persistent.conf` sets
`Storage=persistent`. No size cap of our own; journald's default stops at 4 GB.

First-time setup (from your login on the Pi; the unit files copied over first if they
aren't on `main` yet):

```sh
sudo useradd --system --no-create-home --home-dir /var/lib/nba-live-feeds --shell /usr/sbin/nologin nbafeed
sudo mkdir /opt/nba-live-feeds && sudo chown "$USER": /opt/nba-live-feeds
git clone https://github.com/JakesEmporium/nba-live-feeds.git /opt/nba-live-feeds
python3 -m venv /opt/nba-live-feeds/.venv
/opt/nba-live-feeds/.venv/bin/pip install -r /opt/nba-live-feeds/requirements.txt
sudo install -d -o root -g nbafeed -m 750 /etc/nba-live-feeds
sudo install -m 644 /opt/nba-live-feeds/deploy/nba-feed-* /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl start nba-feed-games.service      # first games and rosters
sudo systemctl enable --now nba-feed-listener.service nba-feed-games.timer nba-feed-tiers.timer
```

After a scoring change, also re-score the saved posts once the listener has restarted, or
old posts stay on their old scores. No post is deleted: the ones that leave a feed are kept,
and `score_changes` keeps their old scores and what matched (see `tools/rescore.py`):

```sh
cd /opt/nba-live-feeds && sudo -u nbafeed env FEED_DB=/var/lib/nba-live-feeds/feed.sqlite \
  .venv/bin/python tools/rescore.py --days 30 --apply
```

Updating after a merge:

```sh
git -C /opt/nba-live-feeds pull
/opt/nba-live-feeds/.venv/bin/pip install -r /opt/nba-live-feeds/requirements.txt   # if requirements.txt changed
sudo install -m 644 /opt/nba-live-feeds/deploy/nba-feed-* /etc/systemd/system/      # if deploy/ changed
sudo systemctl daemon-reload                                                         # if deploy/ changed
sudo systemctl restart nba-feed-listener.service nba-feed-server.service
```

The timers' jobs start fresh each run, so they need no restart. Editing a settings file:
`sudoedit /etc/nba-live-feeds/feed.env`, then `sudo chgrp nbafeed` and `sudo chmod 640` on
it if it's new, then restart the service that reads it.

Checking on it:

```sh
systemctl status nba-feed-listener.service nba-feed-server.service
journalctl -u nba-feed-listener -f            # follow the listener's log (Ctrl+C stops)
journalctl -u nba-feed-server -n 20           # the feed server's last requests
tailscale funnel status                       # what's public (only the feed server)
journalctl -u nba-feed-games -n 20            # the last games run
systemctl list-timers 'nba-feed-*'            # next runs (times shown in UTC)
```

Checked 2026-12-19: the Pi 4 has 4 GB of memory, 4 cores, a fan, and 48 GB free on a 64 GB
card. Measured on the live stream, the listener needs about 2% of one Pi core and 50 MB;
the database grows about 1 GB a month with all 30 teams saved.

**The Pi stays the feed's host** (owner's call, 2026-12-19): howardDB moves to the mini PC
instead. The feed barely uses the Pi, and on separate machines neither can slow or stop
the other. Nothing in the code is Pi-specific all the same: paths come from settings
(`FEED_DB`, `FEED_ACCOUNTS`), and setup is a clone, a venv and the `deploy/` units.

The weak point is the SD card: the listener writes all the time, and a worn card can take
the database with it. Until the SSD, howardDB's copy of the feed's tables is the backup;
losing the card then means a fresh install and the setup above, losing only the posts
since the last copy.

**Later (planned by the owner):**

- **Offload data to howardDB.** Once howardDB copies the feed's tables, the feed's own
  database only needs recent posts (what the feeds serve, plus the 30 days the tier job
  reads), so old posts can be pruned after they're copied. That keeps the card from
  filling. Until then, check storage when the card passes about 70% full.
- **An SSD for the Pi**, in place of the SD card, to end the wear problem.
- **Keep the public hostname** (`nba-feeds.<tailnet>.ts.net`, Funnel, no own domain:
  decided 2026-12-19). A reinstall (for the SSD, or after a card failure) should give the
  Pi back the `nba-feeds` Tailscale name (remove the old machine first). If it can't, set
  the new name in `feed.env` and re-run `tools/publish_feeds.py --apply`.

### Going live (step 7, done 2026-12-19)

Kept as the reference for a reinstall. Decided 2026-12-19: publish now; the moderation plan follows as an enhancement (Bluesky's
own moderation already applies: posts it takes down never show, and readers' mutes and
blocks still work). The public hostname is `nba-feeds.<tailnet>.ts.net`: the Pi's
Tailscale machine name, renamed so it says nothing about the Pi.

**1. Tailscale (admin page, once).** Machines: the Pi, then Edit machine name: `nba-feeds`
(this turns off naming it after the Pi's own name; `ssh` then uses the new name). DNS:
MagicDNS and HTTPS certificates on. Check the tailnet name at the top of the DNS page: the
random `tailXXXX` kind is fine; anything personal in it would be public.

**2. The feed server (on the Pi).** Update first (step 7 changed `deploy/`):

```sh
git -C /opt/nba-live-feeds pull
sudo install -m 644 /opt/nba-live-feeds/deploy/nba-feed-* /etc/systemd/system/
sudo systemctl daemon-reload
```

Then `sudoedit /etc/nba-live-feeds/feed.env`:

```sh
FEED_HOSTNAME=nba-feeds.<tailnet>.ts.net
FEED_PUBLISHER_DID=did:plc:...        # your account's DID
FEED_PORT=3000
FEED_PUBLISHED=all
```

```sh
sudo chgrp nbafeed /etc/nba-live-feeds/feed.env && sudo chmod 640 /etc/nba-live-feeds/feed.env
sudo systemctl enable --now nba-feed-server.service
curl -s http://127.0.0.1:3000/.well-known/did.json   # should show did:web:nba-feeds...
```

**3. Funnel (on the Pi).** Only port 3000 goes public, on HTTPS; SSH and everything else
stay on the tailnet. `--bg` keeps it on across reboots. The first time, it may print a link
to allow Funnel for this machine; open it, then run the command again.

```sh
sudo tailscale funnel --bg 3000
tailscale funnel status
```

Check from outside: on the phone, with Tailscale switched off, open
`https://nba-feeds.<tailnet>.ts.net/.well-known/did.json`.

**4. Publish (on the desktop).** Make an app password in Bluesky (Settings, Privacy and
security, App passwords). In the desktop clone, put the same `feed.env` lines in `feed.env`,
and this in `.env` (both gitignored):

```sh
BSKY_HANDLE=your.handle
BSKY_APP_PASSWORD=xxxx-xxxx-xxxx-xxxx
```

```sh
.venv/bin/python tools/publish_feeds.py                     # dry run: read all 30
.venv/bin/python tools/publish_feeds.py --only DET --apply  # Pistons first; check it in the app
.venv/bin/python tools/publish_feeds.py --apply             # then the rest
```

Re-run with `--apply` after changing a title or description: records are updated in place.
`--remove DET --apply` takes one feed down.

After publishing, revoke the app password; make a new one when the records need changing.

**Moving the server later.** A feed's link is the owner's DID plus its feed name; the
hostname is a field in the record. To move hosts, change `FEED_HOSTNAME` and re-run the
script with `--apply`: saved and pinned feeds follow (not yet tried).

### Checking on the live feeds

**Trying a scoring change on real data** before merging it: check out the branch next to
the live copy and re-score the saved posts with it (the database is opened read-only;
nothing changes). Put the review branch's name in place of `BRANCH`:

```sh
git -C /opt/nba-live-feeds fetch origin BRANCH
git -C /opt/nba-live-feeds worktree add /tmp/scoring-review origin/BRANCH
cd /tmp/scoring-review && sudo -u nbafeed env FEED_DB=/var/lib/nba-live-feeds/feed.sqlite \
  /opt/nba-live-feeds/.venv/bin/python tools/rescore.py --team DET --show 25
cd ~ && git -C /opt/nba-live-feeds worktree remove --force /tmp/scoring-review   # when done
```

It prints, per team, posts in on words before and after, how many would leave and join,
and how many reach 5, the open threshold; then examples for `--team`.

On the Pi. **The show more / show less taps**: posts with the most "less" first, each with
its text and why it got in (score and matched phrases, or the tier). A tap on a post shown
above a reply counts for that parent post, which may not be in the feed itself:

```sh
cd /opt/nba-live-feeds && sudo -u nbafeed env FEED_DB=/var/lib/nba-live-feeds/feed.sqlite \
  FEED_FEEDBACK_DB=/var/lib/nba-live-feeds/feedback.sqlite .venv/bin/python -m feed.feedback --days 7
```

**Near misses**: posts that came one point short (see "Near misses"), counted per team, then
a random sample for one team. `--word blazers` leaves out the ones that only name the city:

```sh
cd /opt/nba-live-feeds && sudo -u nbafeed env FEED_DB=/var/lib/nba-live-feeds/feed.sqlite \
  .venv/bin/python tools/near_misses.py --hours 24 --team POR --word blazers
```

**The latest candidate posts for a team and why each is in or out** (change `'DET'`). Each
row: score, tier, the model's label (None if not checked) and what matched. Remember the
feed needs 5, or 3 from an account with a tier, and with `FEED_USE_LABELS=on` the label
decides where there is one:

```sh
sudo -u nbafeed python3 -c "
import sqlite3
c = sqlite3.connect('file:/var/lib/nba-live-feeds/feed.sqlite?mode=ro', uri=True)
for r in c.execute('''
    SELECT t.score, t.via_tier,
           (SELECT l.label FROM post_labels l WHERE l.uri = p.uri AND l.team = t.team) AS label,
           (SELECT group_concat(m.phrase || ' ' || m.points, ', ') FROM post_matches m
             WHERE m.uri = p.uri AND m.team = t.team) AS matched,
           substr(replace(p.text, char(10), ' '), 1, 100)
    FROM posts p JOIN post_teams t ON t.uri = p.uri AND t.team = 'DET'
    WHERE p.deleted_at IS NULL AND (t.score >= 3 OR t.via_tier IS NOT NULL)
    ORDER BY p.seen_at DESC LIMIT 10'''):
    print(r)"
```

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
- `feed.env` (the feed server's hostname and the owner's DID)
- The SQLite database
- `.gitleaks.local.toml`
- `accounts.local.toml`, or any real account handle in any file
