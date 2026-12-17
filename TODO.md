# To do

Owner's to-do list. Not part of the feed's design (that's README.md).

## Not ready yet

- [ ] **Personal Claude harness.** Install the draft below as a personal `CLAUDE.md`:
  - Cloud sessions: a setup script on the Default cloud environment that writes it to
    `~/.claude/CLAUDE.md` at the start of each session.
  - Desktop: save it as `~/.claude/CLAUDE.md`.
  - Also add a short project `CLAUDE.md` to this repo (like howardDB's), pointing to
    README.md and the pii-scan.

  Draft:

  ```markdown
  # How I work with Claude

  ## Roles
  - I make the decisions; you write the code. I review it, so keep it readable.
  - Go one step at a time. Before each step, say what it does and list the decisions
    it needs, with your recommendation first. Don't build ahead of what I've agreed to.
  - Explain choices in plain language. When I review, point me to the parts worth reading.

  ## Languages
  - Prefer Python and SQL; I can read both. Plain SQL (in .sql files or as query
    strings), no ORM. Keep dependencies minimal and say why when adding one.

  ## Personal data (my repos may become public portfolio pieces)
  - Never put my surname, address, email, phone number, IP addresses (v4 or v6),
    hostnames (including the Pi's real name) or account names in files, commit
    messages or PRs. My first name, Jake, is fine.
  - New repos get my standard pii-scan, copied from pistons-live-feed (not howardDB).
    Run it before pushing; never weaken a rule to get past it. Commit with my GitHub
    noreply address.

  ## Records
  - Write decisions into the repo (README or a decisions/ folder) so they survive
    between sessions and summaries.
  ```

## When ready

- [ ] Fill in `.gitleaks.local.toml` on the desktop (name, address, Pi's real name,
      optional public IP) and paste it into the `GITLEAKS_LOCAL_CONFIG` repo secret.
- [ ] Clone this repo on the desktop and run `pre-commit install`.
- [ ] Turn on GitHub's "Keep my email addresses private" and "Block command line pushes
      that expose my email".
- [ ] Reinstall the GitHub iPhone app if wanted (and re-set it up if it was a 2FA method).
- [ ] Check the Pi's Python version (`python3 --version`) before the listener is written.
