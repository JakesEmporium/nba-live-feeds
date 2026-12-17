# pistons-live-feed

A personal Bluesky custom feed (a "feed generator") for live Detroit Pistons game chatter.

Status: **planning**. No code yet. This file records the decisions made so far, so they
don't depend on any one chat session.

## How it fits together

```
Jetstream ──► listener ──► SQLite ◄── feed server ◄── Bluesky app servers ◄── you scrolling
              (matching)   (post URIs)  (skeleton)      (fill in the posts)
```

1. **Listener (firehose consumer):** reads posts from Jetstream, scores each one against the
   matching rules, and stores matching post URIs with a timestamp in SQLite. Saves its stream
   cursor about once a minute (not every post) to spare the Pi's SD card.
2. **Feed server:** answers `app.bsky.feed.getFeedSkeleton` with a list of post URIs only.
   Also serves `/.well-known/did.json` and `app.bsky.feed.describeFeedGenerator`.
3. **Feed record:** an `app.bsky.feed.generator` record on the owner's account, pointing at
   `did:web:<hostname>`. The hostname must never change once published.

Undecided: run listener and server as one program or two.

## Matching rules

A post is in the feed if **either**:

- its author is on the **creator list** (every post, replies included), or
- it scores **3 or more points**. Replies are scored the same way as top-level posts.

The approach is generous first: let things in, then tighten any rule that pollutes the feed.

### Pistons signals (always active)

| Signal | Points | Notes |
|---|---|---|
| Pistons | 3 | Engine/car uses are rare enough to accept |
| Ausar | 3 | Uncommon name |
| LCA / Little Caesars Arena | 3 | If "LCA" gets noisy, match only all-caps |
| Cade | 2 | Common name, needs one more signal |
| Detroit | 1? | Proposed, not settled |
| Game words (dunk, tipoff, Q4, and-one...) | 1? | Proposed, not settled |

More words to come from analyzing creators' posts.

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

Opposing fans' posts are allowed in. Opponent rosters should come from the same automatic
data source as the schedule (not maintained by hand).

## Open items

- Points for "Detroit" and game words
- Creator word analysis, plus hand-scoring of sample posts
- Optional: a short list of team hashtags (e.g. #DetroitBasketball)
- Schedule and roster data source
- One process or two

## Later (not v1)

- Feed interactions: "Show more / Show less like this" via `app.bsky.feed.sendInteractions`,
  logged with which rules matched, to guide tightening.

## Hosting plan

Raspberry Pi 4, own system user, systemd service, public HTTPS via Tailscale Funnel.
Admin over Tailscale (SSH via the Tailscale web console from the phone).

## Personal-info check

Two checks run [gitleaks](https://github.com/gitleaks/gitleaks) with the same rules
(copied from howardDB):

- **Before each commit**, a pre-commit hook scans what you staged.
- **On every push and pull request**, the `pii-scan` GitHub Action scans the whole history.

The rules come in two parts:

- `.gitleaks.toml` (committed): gitleaks' built-in secret rules plus generic rules for
  email addresses, US phone numbers, private and Tailscale IPs, Tailscale hostnames and
  keys, Bluesky app passwords and home-folder paths. They name no one, so they are safe to publish.
- `.gitleaks.local.toml` (gitignored): your name and home address, which can't be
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
