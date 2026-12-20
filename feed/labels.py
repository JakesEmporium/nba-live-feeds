"""What the model is asked about a post, and which answers let the post into a feed.

The word rules pick the candidates; a small local model then says what each one is about.
The prompt was tested on labelled posts (README, "The model check"). Changing SYSTEM or
question() means testing again and raising PROMPT_VERSION.
"""

import json
import urllib.request
from datetime import datetime, timedelta

PROMPT_VERSION = 1
LABELS = ("main", "shared", "passing", "roundup", "ad", "other")   # the first two are in
WHO = ("person", "news", "automated")
MAX_TEXT = 900   # characters of the post (with its link card and alt text) the model reads

# The fixed part goes first, so the model server can reuse its work on it between posts.
SYSTEM = """You help run live feeds on Bluesky, one for each NBA team. Fans open their team's feed to follow the chatter through the day and to talk about the game while it's being played. A good feed feels like sitting with other fans: reactions, opinions, jokes, complaints, news, injuries, trades, highlights and score talk. Posts can be short, emotional or badly spelled. They don't need to be important, only really about the team.

Posts reach you because they contain a word linked to the team. Often that word means something else, and your job is to notice. Rosters you are given are current: trust them over what you remember.

Pick the label that fits best:
main: mostly about this team, its players, coach or fans
shared: about a game, trade or rivalry between this team and another
passing: mostly about something else, only mentions this team
roundup: covers many teams or many sports
ad: selling or promoting something
other: not about this NBA team at all

Then pick who is talking:
person: someone's own words
news: a reporter, outlet or article headline
automated: a bot, such as score, injury, stats or odds updates

Examples:
Team: Miami Heat. Post: "this heat is unbearable, AC broke again" -> other, person
Team: Miami Heat. Post: "Spo needs to call a timeout, we look gassed" -> main, person
Team: Utah Jazz. Post: "FINAL: Jazz 101, Suns 99" -> shared, automated
Team: Chicago Bulls. Post: "1998 Bulls starter jacket, size L, $60 shipped" -> ad, person
Team: Utah Jazz. Post: "Tonight's scores: Jazz 101 Suns 99, Nets 88 Magic 90, Bulls 120 Kings 118" -> roundup, automated
Team: Chicago Bulls. Post: "My dad loved the Bulls, opera and bad puns. Miss him." -> passing, person
Team: Phoenix Suns. Post: "Suns sign veteran guard to two-year deal, per sources" -> main, news"""

ANSWER_FORMAT = {
    "type": "object",
    "properties": {"label": {"type": "string", "enum": list(LABELS)},
                   "who": {"type": "string", "enum": list(WHO)}},
    "required": ["label", "who"],
}


class ModelUnavailable(Exception):
    """The model server can't be reached, or answered with an error: try again later."""


class BadAnswer(Exception):
    """The model answered, but not with a usable label."""


def game_status(team: str, seen_at: str, games: list[tuple[str, str, str]], names: dict[str, str]) -> str:
    """What the team was doing when the post was seen. `games` is [(tipoff, home, away)]."""
    seen = datetime.fromisoformat(seen_at)
    for tipoff_text, home, away in games:
        if team not in (home, away):
            continue
        tipoff = datetime.fromisoformat(tipoff_text.replace("Z", "+00:00"))
        opponent = names[away if team == home else home]
        over = tipoff + timedelta(hours=2.75)
        if tipoff <= seen < over:
            return f"playing the {opponent} now"
        if tipoff - timedelta(hours=3) <= seen < tipoff:
            return f"about to play the {opponent}"
        if over <= seen < tipoff + timedelta(hours=6):
            return f"just finished playing the {opponent}"
    return "no game on"


def question(name: str, players: list[str], status: str, text: str) -> str:
    return (f"Team: {name}\nPlayers: {', '.join(players)}\nRight now: {status}\n\n"
            f"Post:\n<post>\n{text[:MAX_TEXT]}\n</post>")


def ask(url: str, model: str, user_text: str, timeout: float = 120) -> dict:
    """The model's answer about one post: {"label": ..., "who": ...}. `url` is the Ollama server."""
    body = json.dumps({
        "model": model, "stream": False, "think": False, "format": ANSWER_FORMAT,
        "keep_alive": -1,   # stay loaded: loading takes far longer than answering
        "options": {"temperature": 0, "num_ctx": 2048, "num_predict": 40},
        "messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": user_text}],
    }).encode()
    request = urllib.request.Request(url.rstrip("/") + "/api/chat", body,
                                     {"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            answer = json.load(response)
    except (OSError, ValueError) as e:   # refused, timed out, HTTP error, or not JSON
        raise ModelUnavailable(str(e)) from e
    try:
        found = json.loads(answer["message"]["content"])
        label, who = found["label"], found["who"]
    except (KeyError, TypeError, ValueError) as e:
        raise BadAnswer(repr(e)) from e
    if label not in LABELS or who not in WHO:
        raise BadAnswer("unknown label")
    return {"label": label, "who": who}
