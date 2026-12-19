# To do

Owner's to-do list. Not part of the feed's design (that's README.md).

## Not ready yet

- [ ] **Personal Claude harness:** moved to the claude-harness repo, which now holds the
      draft and the general PII scan. Once that's settled, add a short project `CLAUDE.md` here.

## When ready

- [x] Fill in `.gitleaks.local.toml` on the desktop (name, address, Pi's real name,
      optional public IP) and paste it into the `GITLEAKS_LOCAL_CONFIG` repo secret.
- [x] Clone this repo on the desktop and run `pre-commit install`.
- [x] Turn on GitHub's "Keep my email addresses private" and "Block command line pushes
      that expose my email".
- [x] Check the Pi's Python version: 3.13.5.
- [x] Delete the merged step branches on GitHub; only `main` is left (2026-12-19).
- [ ] Go live (README, "Going live"): Tailscale name `nba-feeds` and HTTPS, `feed.env` on
      the Pi and desktop, start the server, Funnel, then publish (Pistons first).
- [ ] After publishing all 30: revoke the app password in Bluesky.
- [ ] Delete the merged `step-7-publish` branch on GitHub.
