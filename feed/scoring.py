"""Score a post's text against the matching rules in rules.toml.

The one function most code needs is `score(text)`, which returns the points and the
phrases that matched. `wanted_language(langs)` decides whether a post is scored at all.
"""

import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

RULES_PATH = Path(__file__).with_name("rules.toml")

# Name endings ESPN includes but fans usually leave off ("Ronald Holland II").
NAME_SUFFIXES = re.compile(r"\s+(ii|iii|iv|jr\.?|sr\.?)$", re.IGNORECASE)


@dataclass
class Score:
    points: int = 0
    matched: dict[str, int] = field(default_factory=dict)  # phrase -> points


def load_phrases(path: Path = RULES_PATH) -> tuple[dict[str, int], int]:
    """Read rules.toml and return ({phrase: points}, threshold).

    Every source of points (tiers, permanent nicknames, roster names and roster
    nicknames) ends up in one flat table, all lowercase.
    """
    rules = tomllib.loads(path.read_text())
    phrases: dict[str, int] = {}

    def add(phrase: str, points: int) -> None:
        phrase = phrase.lower()
        # If a phrase appears twice, the higher value wins.
        phrases[phrase] = max(points, phrases.get(phrase, 0))

    for tier in rules.get("tier", []):
        for phrase in tier["phrases"]:
            add(phrase, tier["points"])

    for phrase, points in rules.get("permanent", {}).items():
        add(phrase, points)

    roster = rules.get("roster", {})
    full_points = roster.get("full_name_points", 3)
    players = roster.get("players", [])
    for player in players:
        add(NAME_SUFFIXES.sub("", player), full_points)
        for alias in roster.get("aliases", {}).get(player, []):
            add(alias, full_points)
    for phrase, nick in roster.get("nicknames", {}).items():
        if nick["player"] in players:  # off once the player leaves the roster
            add(phrase, nick["points"])

    return phrases, rules.get("threshold", 3)


def _pattern(phrase: str) -> re.Pattern:
    # Not preceded by a letter, digit or '#', and not followed by one, so "cade"
    # misses "cascade" and "pistons" misses "#pistons" (which has its own entry).
    # An optional 's lets "cade's" match "cade".
    return re.compile(r"(?<![\w#])" + re.escape(phrase) + r"(?:'s)?(?!\w)")


PHRASES, THRESHOLD = load_phrases()
PATTERNS = {phrase: _pattern(phrase) for phrase in PHRASES}


def score(text: str) -> Score:
    """Add up the points for every phrase found in the text (each phrase once)."""
    text = text.lower().replace("\u2019", "'")  # curly apostrophe -> straight

    spans: dict[str, list[tuple[int, int]]] = {}
    for phrase, pattern in PATTERNS.items():
        found = [m.span() for m in pattern.finditer(text)]
        if found:
            spans[phrase] = found

    def inside_longer_match(span: tuple[int, int], phrase: str) -> bool:
        start, end = span
        return any(
            other != phrase and o_start <= start and end <= o_end and (o_end - o_start) > (end - start)
            for other, other_spans in spans.items()
            for o_start, o_end in other_spans
        )

    result = Score()
    for phrase, found in spans.items():
        # Skip a phrase only if every place it appears is part of a longer match
        # ("cade" inside "cade cunningham").
        if all(inside_longer_match(span, phrase) for span in found):
            continue
        result.matched[phrase] = PHRASES[phrase]
        result.points += PHRASES[phrase]
    return result


def wanted_language(langs: list[str] | None) -> bool:
    """Score posts tagged English or not tagged at all; skip other languages."""
    if not langs:
        return True
    return any(lang.lower().startswith("en") for lang in langs)
