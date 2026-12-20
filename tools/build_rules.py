"""Build the generated rules files for the 29 teams other than the Pistons.

    .venv/bin/pip install wordfreq        # development only; the Pi doesn't need it
    .venv/bin/python tools/build_rules.py

Reads ESPN's public team and roster data, rules/nicknames.csv (the nickname registry's
calls) and rules/players.toml (hand-set player words), and writes:

    rules/rosters.toml             every team's roster today (all 30 teams)
    rules/teams/<CODE>.toml        team words for the 29 generated teams (not DET.toml)
    rules/players.generated.toml   player words for players not in rules/players.toml
    rules/name_calls.csv           every generated name call and why, for review

The judgments (README, "All-team matching", decisions 3, 4, 9, 11, 12 and 13) are made
here, so re-running it after a trade or a new season gives the same kind of answers:

- Team names: clean names 3 ("Celtics"); team names that are everyday words 1 alone and
  3 with their city ("Miami Heat"). City alone 1, except LA, Los Angeles and New York.
- Hashtags: #<Name> (3 if the name is clean, 1 if not), #<City><Name> 3, and slogans.
- Players: full name 5 (set in rules/shared.toml). Last names 3 if they mean only that player, 1 if common;
  first names 1 if uncommon and no other current player has them, otherwise nothing.
  "Common" is measured with wordfreq (how often a word appears in everyday English),
  with a few overrides below where the number gets it wrong.
- Coaches: full name 3, last name judged like a player's. Arenas: 1 (shared with concerts and other sports).
"""

import csv
import json
import re
import sys
import tomllib
import unicodedata
import urllib.request
from collections import Counter, defaultdict
from datetime import date
from pathlib import Path

try:
    from wordfreq import zipf_frequency
except ImportError:
    sys.exit("wordfreq is needed to build the rules: .venv/bin/pip install wordfreq")

ROOT = Path(__file__).resolve().parent.parent
RULES = ROOT / "rules"
sys.path.insert(0, str(ROOT))
from feed.games import ESPN_CODES  # noqa: E402  (ESPN's abbreviations -> our codes)
ESPN = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba/teams"

HAND_TEAM = "DET"  # the Pistons' team file is set by hand

# Zipf scale: about 1 = once per billion words, 3 = once per million, 5 = once per 10,000.
UNIQUE_BELOW = 3.0        # a last name rarer than this means the player (3 points)
UNCOMMON_FIRST_BELOW = 3.0  # a first name rarer than this is worth 1

# Where the number gets it wrong. Last names: 3 = means the player, 1 = common elsewhere.
LAST_NAME_CALLS = {
    "durant": 2,                         # Kevin Durant, but also French and Catalan for "during"
    "dort": 1,                           # German for "there"
    "wiseman": 1, "splitter": 1, "youngblood": 1, "pullin": 1, "swain": 1,  # words
    "nori": 1, "bamba": 1, "camara": 1, "cryer": 1,                         # words elsewhere
    "tomlin": 1, "woodson": 1, "boswell": 1,  # also well-known football names
}
# First names worth 1 even though another player shares them or they're more common.
FIRST_NAME_CALLS = {"luka": "Luka Dončić", "lebron": "LeBron James"}
# First names that are everyday words or slang, so they score nothing.
FIRST_NAME_SKIP = {"scoot", "oso", "vit", "ayo", "koa", "kam", "leaky", "bub", "tre", "ja",
                   "aday", "tobe", "nique"}

# Coaches whose full name is also someone else well known (a football team's owner).
SHARED_COACH_NAMES = {"mike brown"}

# Per team, Claude's calls (decisions 3, 4, 9, 13).
#   city: 1 point each (none for LA / New York, which two teams share)
#   names: team names and short forms: 4 if clean, 1 if an everyday word
#   full: city + everyday name phrases, 5 (as a clean name and its city add up to)
#   tags: slogan hashtags, with points
#   arena: current arena name(s), with points (ESPN's venue field is out of date for
#          several teams, so arenas are set here)
TEAMS = {
    "ATL": dict(city=["atlanta"], names={"hawks": 1}, full=["atlanta hawks"],
                tags={"#truetoatlanta": 5}, arena={"state farm arena": 1}),
    "BOS": dict(city=["boston"], names={"celtics": 4, "celts": 2}, full=[],
                tags={"#differenthere": 5, "#bleedgreen": 1}, arena={"td garden": 1}),
    "BKN": dict(city=["brooklyn"], names={"nets": 1}, full=["brooklyn nets"],
                tags={"#netsworld": 5}, arena={"barclays center": 1}),
    "CHA": dict(city=["charlotte"], names={"hornets": 4}, full=[],
                tags={"#letsfly": 1, "#allfly": 5}, arena={"spectrum center": 1}),
    "CHI": dict(city=["chicago"], names={"bulls": 1}, full=["chicago bulls"],
                tags={"#bullsnation": 5, "#seered": 1}, arena={"united center": 1}),
    "CLE": dict(city=["cleveland"], names={"cavaliers": 1, "cavs": 4},
                full=["cleveland cavaliers"], tags={"#letemknow": 1},
                arena={"rocket arena": 1, "rocket mortgage fieldhouse": 1}),
    "DAL": dict(city=["dallas"], names={"mavericks": 1, "mavs": 4}, full=["dallas mavericks"],
                tags={"#mffl": 5}, arena={"american airlines center": 1}),
    "DEN": dict(city=["denver"], names={"nuggets": 1, "nugs": 2}, full=["denver nuggets"],
                tags={"#milehighbasketball": 5}, arena={"ball arena": 1}),
    "GSW": dict(city=["golden state", "san francisco"], names={"warriors": 1, "dubs": 1},
                full=["golden state warriors"], tags={"#dubnation": 5},
                arena={"chase center": 1}),
    "HOU": dict(city=["houston"], names={"rockets": 1}, full=["houston rockets"],
                tags={"#clutchcity": 1}, arena={"toyota center": 1}),
    "IND": dict(city=["indiana", "indianapolis"], names={"pacers": 4}, full=[],
                tags={"#boombaby": 1}, arena={"gainbridge fieldhouse": 1}),
    "LAC": dict(city=[], names={"clippers": 1, "clips": 1},
                full=["la clippers", "los angeles clippers"], tags={"#clippernation": 5},
                arena={"intuit dome": 1}),
    "LAL": dict(city=[], names={"lakers": 4, "laker": 4}, full=[],
                tags={"#lakeshow": 5, "#lakerswin": 5}, arena={"crypto.com arena": 1}),
    "MEM": dict(city=["memphis"], names={"grizzlies": 1, "grizz": 1},
                full=["memphis grizzlies"], tags={"#grindcity": 5, "#bigmemphis": 5},
                arena={"fedexforum": 1}),
    "MIA": dict(city=["miami"], names={"heat": 1}, full=["miami heat"],
                tags={"#heatculture": 5, "#heatnation": 5}, arena={"kaseya center": 1}),
    "MIL": dict(city=["milwaukee"], names={"bucks": 1}, full=["milwaukee bucks"],
                tags={"#fearthedeer": 5}, arena={"fiserv forum": 1}),
    "MIN": dict(city=["minnesota", "minneapolis"], names={"timberwolves": 4, "wolves": 1},
                full=["minnesota wolves"], tags={"#raisedbywolves": 1},
                arena={"target center": 1}),
    "NOP": dict(city=["new orleans", "nola"], names={"pelicans": 1, "pels": 4},
                full=["new orleans pelicans"], tags={"#wbd": 1}, arena={"smoothie king center": 1}),
    "NYK": dict(city=[], names={"knicks": 4, "knick": 1}, full=[],
                tags={"#newyorkforever": 5, "#knickstape": 5},
                arena={"madison square garden": 1, "msg": 1}),
    "OKC": dict(city=["oklahoma city", "okc"], names={"thunder": 1},
                full=["oklahoma city thunder", "okc thunder"], tags={"#thunderup": 5},
                arena={"paycom center": 1}),
    "ORL": dict(city=["orlando"], names={"magic": 1}, full=["orlando magic"],
                tags={"#magictogether": 5}, arena={"kia center": 1}),
    "PHI": dict(city=["philadelphia", "philly"], names={"76ers": 4, "sixers": 4}, full=[],
                tags={"#philaunite": 5}, arena={"xfinity mobile arena": 1, "wells fargo center": 1}),
    "PHX": dict(city=["phoenix"], names={"suns": 1}, full=["phoenix suns"],
                tags={"#wearethevalley": 5, "#rallythevalley": 5},
                arena={"mortgage matchup center": 1, "footprint center": 1}),
    "POR": dict(city=["portland"], names={"trail blazers": 4, "blazers": 1},
                full=["portland blazers"], tags={"#ripcity": 5}, arena={"moda center": 1}),
    "SAC": dict(city=["sacramento"], names={"kings": 1}, full=["sacramento kings"],
                tags={"#lightthebeam": 5, "#sacramentoproud": 1}, arena={"golden 1 center": 1}),
    "SAS": dict(city=["san antonio"], names={"spurs": 1}, full=["san antonio spurs"],
                tags={"#gospursgo": 5, "#porvida": 1}, arena={"frost bank center": 1}),
    "TOR": dict(city=["toronto"], names={"raptors": 4, "raps": 1}, full=[],
                tags={"#wethenorth": 5}, arena={"scotiabank arena": 1}),
    "UTA": dict(city=["utah", "salt lake city"], names={"jazz": 1}, full=["utah jazz"],
                tags={"#takenote": 1}, arena={"delta center": 1}),
    "WAS": dict(city=["washington"], names={"wizards": 1, "wiz": 1}, full=["washington wizards"],
                tags={"#dcaboveall": 1}, arena={"capital one arena": 1}),
}

SUFFIX = re.compile(r"\s+(ii|iii|iv|jr\.?|sr\.?)$", re.IGNORECASE)


def plain(text: str) -> str:
    """Lowercase, accents removed (the same as feed/scoring.py does to posts)."""
    text = unicodedata.normalize("NFKD", text.replace("\u2019", "'"))
    return "".join(c for c in text if not unicodedata.combining(c)).lower()


def zipf(word: str) -> float:
    return zipf_frequency(word, "en")


def get(url: str) -> dict:
    with urllib.request.urlopen(url, timeout=30) as response:
        return json.load(response)


def fetch_teams() -> dict:
    """{code: {id, name, location, nick, players, coaches}} from ESPN."""
    out = {}
    for entry in get(ESPN)["sports"][0]["leagues"][0]["teams"]:
        team = entry["team"]
        code = ESPN_CODES.get(team["abbreviation"], team["abbreviation"])
        roster = get(f"{ESPN}/{team['id']}/roster")
        out[code] = {
            "id": int(team["id"]),
            "name": team["displayName"],
            "location": team["location"],
            "nick": team["name"],
            "players": [a["fullName"] for a in roster["athletes"]],
            "coaches": [f"{c['firstName']} {c['lastName']}" for c in roster.get("coach", [])],
        }
    if len(out) != 30 or set(out) != set(TEAMS) | {HAND_TEAM}:
        sys.exit(f"expected the 30 NBA teams from ESPN, got {sorted(out)}")
    return out


def split_name(full: str) -> tuple[str, str]:
    """('first', 'last') in plain lowercase, without II / Jr."""
    first, _, last = SUFFIX.sub("", plain(full)).partition(" ")
    return first, last


def judge_last(last: str, shared: bool) -> tuple[int, str]:
    if shared:
        return 1, "shared with another player or coach"
    if last in LAST_NAME_CALLS:
        return LAST_NAME_CALLS[last], "override"
    z = zipf(last)
    return (3, f"rare ({z:.2f})") if z < UNIQUE_BELOW else (1, f"common ({z:.2f})")


def judge_first(first: str, full: str, shared: bool) -> tuple[int, str]:
    if FIRST_NAME_CALLS.get(first) == full:
        return 1, "override"
    letters = first.replace(".", "").replace("'", "")
    if len(letters) <= 2 or "." in first:
        return 0, "initials or too short"
    if first in FIRST_NAME_SKIP:
        return 0, "everyday word"
    if shared:
        return 0, "shared with another player"
    z = zipf(first)
    return (1, f"uncommon ({z:.2f})") if z < UNCOMMON_FIRST_BELOW else (0, f"common ({z:.2f})")


def load_nicknames() -> dict[str, dict[str, int]]:
    """{player: {phrase: points}} for the registry nicknames kept (points > 0)."""
    found: dict[str, dict[str, int]] = defaultdict(dict)
    with open(RULES / "nicknames.csv", newline="") as f:
        for row in csv.DictReader(f):
            if int(row["points"]) > 0:
                found[row["player"]][plain(row["phrase"])] = int(row["points"])
    return found


def toml_list(items) -> str:
    return "[" + ", ".join(json.dumps(i, ensure_ascii=False) for i in items) + "]"


def words_block(words: dict[str, int]) -> list[str]:
    """TOML lines `3 = [...]` etc. for {phrase: points}."""
    lines = []
    for points in (5, 4, 3, 2, 1):
        group = sorted(p for p, pts in words.items() if pts == points)
        if group:
            lines.append(f"{points} = {toml_list(group)}")
    return lines


def main() -> None:
    teams = fetch_teams()
    hand_players = tomllib.loads((RULES / "players.toml").read_text())
    nicknames = load_nicknames()
    today = date.today().isoformat()
    header = f"# GENERATED by tools/build_rules.py on {today}. Don't edit by hand: change the\n" \
             "# calls in the script (or rules/nicknames.csv) and run it again.\n"

    # Rosters for all 30 teams.
    lines = [header, f'as_of = "{today}"', ""]
    for code in sorted(teams):
        lines += [f"[{code}]", f"players = {toml_list(teams[code]['players'])}", ""]
    (RULES / "rosters.toml").write_text("\n".join(lines))

    # Which first and last names more than one person in the league has.
    people = [(code, p) for code, t in teams.items() for p in t["players"]]
    coaches = [(code, c) for code, t in teams.items() if code != HAND_TEAM for c in t["coaches"]]
    firsts = Counter(split_name(p)[0] for _, p in people)
    lasts = Counter(split_name(p)[1] for _, p in people + coaches)

    calls = []  # rows for name_calls.csv

    # Player words for everyone not set by hand.
    lines = [header, "# Keyed by player; the full name (5) is added automatically.", ""]
    for code, player in sorted(people, key=lambda x: x[1]):
        if player in hand_players:
            continue
        first, last = split_name(player)
        words: dict[str, int] = {}
        pts, why = judge_last(last, lasts[last] > 1)
        words[last] = pts
        calls.append((code, player, "last name", last, pts, why))
        pts, why = judge_first(first, player, firsts[first] > 1)
        if pts:
            words[first] = pts
        calls.append((code, player, "first name", first, pts, why))
        for phrase, pts in nicknames.get(player, {}).items():
            words[phrase] = max(pts, words.get(phrase, 0))
        lines += [f"[{json.dumps(player, ensure_ascii=False)}]", *words_block(words), ""]
    (RULES / "players.generated.toml").write_text("\n".join(lines))

    # Team words for the 29 generated teams.
    for code, info in sorted(TEAMS.items()):
        team = teams[code]
        words: dict[str, int] = {}

        def add(phrase, pts, kind, why=""):
            phrase = plain(phrase)
            words[phrase] = max(pts, words.get(phrase, 0))
            calls.append((code, team["name"], kind, phrase, pts, why))

        for city in info["city"]:
            add(city, 1, "city")
        for name, pts in info["names"].items():
            add(name, pts, "team name", "clean" if pts == 4 else "everyday word")
            squashed = name.replace(" ", "")
            add("#" + squashed, 5 if pts == 4 else pts, "hashtag")
        for full in info["full"]:
            add(full, 5, "city and team name")  # like "Detroit" 1 + "Pistons" 4
        add("#" + plain(team["location"] + team["nick"]).replace(" ", "").replace(".", ""),
            5, "hashtag")
        for tag, pts in info["tags"].items():
            add(tag, pts, "slogan hashtag")
        for arena, pts in info["arena"].items():
            add(arena, pts, "arena", "shared with concerts and other sports")
        for coach in team["coaches"]:
            name = SUFFIX.sub("", coach)
            add(name, 3 if plain(name) in SHARED_COACH_NAMES else 5, "coach full name")
            last = split_name(coach)[1]
            pts, why = judge_last(last, lasts[last] > 1)
            add(last, pts, "coach last name", why)

        out = [header, f'code = "{code}"', f'name = {json.dumps(team["name"])}',
               f"espn_id = {team['id']}", "", "[words]", *words_block(words), ""]
        (RULES / "teams" / f"{code}.toml").write_text("\n".join(out))

    with open(RULES / "name_calls.csv", "w", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(["team", "who", "kind", "phrase", "points", "why"])
        writer.writerows(sorted(calls))

    print(f"wrote rosters for {len(teams)} teams, {len(TEAMS)} team files, "
          f"{len(calls)} name calls")


if __name__ == "__main__":
    main()
