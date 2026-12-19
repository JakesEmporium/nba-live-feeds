"""Score a post for every NBA team, using the rules in rules/.

The one function most code needs is `score(text)`, which returns, for each team the post
mentions, its points and the phrases that matched. `post_text(record)` gathers the text
to score from a post (its text, link card and image alt text), and `wanted_language(langs)`
decides whether a post is scored at all.

Where the points come from (all lowercase, accents removed):
  rules/shared.toml          threshold and game words
  rules/teams/<CODE>.toml    each team's own words (DET by hand, the rest generated)
  rules/rosters.toml         which players are on which team (the database's daily
                             rosters replace it once feed/games.py has run)
  rules/players.toml         player words set by hand (the Pistons)
  rules/players.generated.toml   everyone else's player words
"""

import re
import tomllib
import unicodedata
from dataclasses import dataclass, field
from pathlib import Path

RULES_DIR = Path(__file__).resolve().parent.parent / "rules"

# Name endings ESPN includes but fans usually leave off ("Ronald Holland II").
NAME_SUFFIXES = re.compile(r"\s+(ii|iii|iv|jr\.?|sr\.?)$", re.IGNORECASE)


@dataclass
class TeamScore:
    points: int = 0
    matched: dict[str, int] = field(default_factory=dict)  # phrase -> points


@dataclass
class Rules:
    threshold: int
    game_words: set[str]
    phrases: dict[str, dict[str, int]]  # phrase -> {team: points}
    teams: dict[str, dict]              # team code -> its rules file (name, espn_id...)
    shared: dict                        # all of shared.toml (tier settings live here)
    pattern: re.Pattern


def plain(text: str) -> str:
    """Lowercase, accents removed, curly apostrophes made straight ("Jokić's" -> "jokic's")."""
    text = unicodedata.normalize("NFKD", text.replace("\u2019", "'"))
    return "".join(c for c in text if not unicodedata.combining(c)).lower()


def _words(table: dict) -> dict[str, int]:
    """Turn a `3 = [...]`, `2 = [...]`, `1 = [...]` table into {phrase: points}."""
    out = {}
    for points, phrases in table.items():
        if points.isdigit():
            for phrase in phrases:
                out[phrase] = int(points)
    return out


def load_rules(rules_dir: Path = RULES_DIR, rosters: dict | None = None) -> Rules:
    """Read the rules. `rosters` ({team: {"players": [...]}}, from db.load_rosters) replaces
    the committed snapshot in rosters.toml when given."""
    shared = tomllib.loads((rules_dir / "shared.toml").read_text())
    phrases: dict[str, dict[str, int]] = {}

    def add(phrase: str, team: str, points: int) -> None:
        by_team = phrases.setdefault(plain(phrase), {})
        # If a phrase appears twice for one team, the higher value wins.
        by_team[team] = max(points, by_team.get(team, 0))

    teams = {}
    for path in sorted((rules_dir / "teams").glob("*.toml")):
        team = tomllib.loads(path.read_text())
        teams[team["code"]] = team
        for phrase, points in _words(team.get("words", {})).items():
            add(phrase, team["code"], points)

    # Player words follow the player to whichever team has him on its roster.
    players = tomllib.loads((rules_dir / "players.generated.toml").read_text())
    players.update(tomllib.loads((rules_dir / "players.toml").read_text()))  # hand wins
    if rosters is None:
        rosters = tomllib.loads((rules_dir / "rosters.toml").read_text())
    for team, roster in rosters.items():
        if not isinstance(roster, dict):
            continue  # as_of
        for player in roster["players"]:
            entry = players.get(player, {})
            add(NAME_SUFFIXES.sub("", player), team, 3)
            for alias in entry.get("aliases", []):
                add(alias, team, 3)
            for phrase, points in _words(entry).items():
                add(phrase, team, points)

    game_words = {plain(w) for w in shared.get("game_words", [])}
    return Rules(
        threshold=shared.get("threshold", 3),
        game_words=game_words,
        phrases=phrases,
        teams=teams,
        shared=shared,
        pattern=_pattern(set(phrases) | game_words),
    )


def _trie_regex(words: list[str]) -> str:
    """One regex matching any of `words`, built as a tree of shared beginnings.

    A plain "a|b|c|..." of a few thousand phrases would try every phrase at every letter
    of every post; sharing beginnings ("ja" -> "jalen", "james"...) keeps it fast.
    Longer phrases are tried first, so "cade cunningham" wins over "cade".
    """
    tree: dict = {}
    for word in words:
        node = tree
        for char in word:
            node = node.setdefault(char, {})
        node[""] = True

    def build(node: dict) -> str:
        ends_here = "" in node
        branches = [re.escape(char) + build(child)
                    for char, child in sorted(node.items()) if char != ""]
        if not branches:
            return ""
        inner = branches[0] if len(branches) == 1 else "(?:" + "|".join(branches) + ")"
        if ends_here:
            # The longer phrase is tried first; if it doesn't fit, the shorter one ends here.
            return "(?:" + inner + ")?"
        return inner

    return build(tree)


def _pattern(words: set[str]) -> re.Pattern:
    # Not preceded by a letter, digit or '#', and not followed by one, so "cade" misses
    # "cascade" and "pistons" misses "#pistons" (which has its own entry). An optional
    # 's lets "cade's" match "cade".
    return re.compile(r"(?<![\w#])(" + _trie_regex(sorted(words)) + r")(?:'s)?(?!\w)")


RULES = load_rules()
THRESHOLD = RULES.threshold


# Web links in a post's text: "https://..." and bare "site.com/path" (Bluesky shortens
# links in the text to "www.espn.com/nba/g..."). Removed before scoring, so a word inside
# a link ("/LCA-2025.jpg") doesn't count; a link card's title and description still do.
LINKS = re.compile(r"https?://\S+|(?<![\w@])[\w-]+(?:\.[\w-]+)*\.[a-z]{2,}/\S*", re.IGNORECASE)


def score(text: str, rules: Rules = RULES) -> dict[str, TeamScore]:
    """Points per team for the text: {team: TeamScore}, only teams with 1+ points.

    Links are removed first. Each phrase counts once. Matches don't overlap, and the
    longest phrase at each place wins, so a shorter phrase inside a longer one isn't
    counted again. Game words add 1 each, but only to teams the post already has a
    point for.
    """
    text = LINKS.sub(" ", text)
    found = dict.fromkeys(m.group(1) for m in rules.pattern.finditer(plain(text)))

    result: dict[str, TeamScore] = {}
    for phrase in found:
        for team, points in rules.phrases.get(phrase, {}).items():
            team_score = result.setdefault(team, TeamScore())
            team_score.matched[phrase] = points
            team_score.points += points

    game = [phrase for phrase in found if phrase in rules.game_words]
    for team_score in result.values():
        for phrase in game:
            if phrase not in team_score.matched:
                team_score.matched[phrase] = 1
                team_score.points += 1
    return result


def post_text(record: dict) -> tuple[str, str]:
    """A post's own text, and the extra text scored with it: a link card's title and
    description, and images' (or a video's) alt text, one per line."""
    extra = []

    def from_embed(embed: dict) -> None:
        kind = embed.get("$type", "")
        if kind == "app.bsky.embed.external":
            card = embed.get("external", {})
            extra.extend([card.get("title", ""), card.get("description", "")])
        elif kind == "app.bsky.embed.images":
            extra.extend(image.get("alt", "") for image in embed.get("images", []))
        elif kind == "app.bsky.embed.video":
            extra.append(embed.get("alt", ""))
        elif kind == "app.bsky.embed.recordWithMedia":
            from_embed(embed.get("media", {}))  # a quote post with its own pictures or link

    from_embed(record.get("embed") or {})
    return record.get("text") or "", "\n".join(e for e in extra if e)


def wanted_language(langs: list[str] | None) -> bool:
    """Score posts tagged English or not tagged at all; skip other languages."""
    if not langs:
        return True
    return any(lang.lower().startswith("en") for lang in langs)
