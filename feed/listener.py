"""Listener, step 1: connect to Jetstream and print new Bluesky posts.

Jetstream is a public stream of everything happening on Bluesky, sent as JSON over a
websocket. We ask it for posts only (the `app.bsky.feed.post` collection), so each
message is one post being created, edited or deleted.

This step only prints posts. Scoring, the database and the cursor come in later steps.

Run it from the repo root:

    .venv/bin/python -m feed.listener

Stop it with Ctrl+C.
"""

import json
import os

from websockets.sync.client import connect

# Which Jetstream server to read from. Bluesky runs a few public ones; set the
# JETSTREAM_URL environment variable to use a different one without editing code.
JETSTREAM_URL = os.environ.get(
    "JETSTREAM_URL", "wss://jetstream2.us-east.bsky.network/subscribe"
)

# Only send us posts, not likes, follows, reposts and so on.
WANTED_COLLECTION = "app.bsky.feed.post"


def post_uri(did: str, rkey: str) -> str:
    """Build a post's permanent address (its AT URI) from the author's ID and record key.

    This address is what the feed server will hand back to Bluesky later.
    """
    return f"at://{did}/{WANTED_COLLECTION}/{rkey}"


def handle_message(raw: str) -> None:
    """Print one Jetstream message if it is a newly created post."""
    event = json.loads(raw)

    # Jetstream also sends account and identity events; we only want commits.
    if event.get("kind") != "commit":
        return

    commit = event["commit"]
    # "create" is a new post. "update" and "delete" are ignored for now.
    if commit.get("operation") != "create":
        return

    record = commit.get("record", {})
    text = record.get("text", "").replace("\n", " / ")
    is_reply = "reply" in record
    langs = ",".join(record.get("langs", [])) or "?"

    uri = post_uri(event["did"], commit["rkey"])
    marker = "reply" if is_reply else "post "
    print(f"[{marker}] [{langs}] {text[:100]}")
    print(f"          {uri}")


def main() -> None:
    url = f"{JETSTREAM_URL}?wantedCollections={WANTED_COLLECTION}"
    print(f"Connecting to {url}")
    with connect(url, max_size=2**22) as websocket:
        print("Connected. Printing new posts (Ctrl+C to stop).")
        for raw in websocket:
            handle_message(raw)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nStopped.")
