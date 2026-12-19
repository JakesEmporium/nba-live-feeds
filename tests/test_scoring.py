"""Tests for feed/scoring.py, using the real rules in rules/.

The first seven cases are real posts the owner hand-scored on 2026-12-17
(README.md, "Word analysis"); they're checked for the Pistons.
Run with: .venv/bin/python -m pytest
"""

import pytest

from feed.scoring import THRESHOLD, post_text, score, wanted_language


def det(text):
    """The Pistons' score for a text: (points, matched)."""
    result = score(text).get("DET")
    return (result.points, result.matched) if result else (0, {})


# (post text, expected Pistons points, in the Pistons feed?)
HAND_SCORED = [
    ("In quarter-sawn oak, ray fleck shows clearest on the broad face", 0, False),
    ("O Senado aprovou projeto que regulamenta as big techs. O Cade fiscalizará o setor", 2, False),
    ("and joe rogan interviews are the lincoln-douglas debates", 1, False),
    ("I want to know why were often so weak in the first quarter.", 0, False),
    ("Love Ron. Hope he sticks.", 0, False),        # "ron" removed 2026-12-19
    ("I hope we can shock the world and peel off Siakam at the deadline. "
     "He is a dream fit for the Pistons (or really any team lol)", 2, False),
    ("Pistons might be lucky they aren't scheduled to play Sunday or Monday..", 2, False),
    # The owner scored both of these in. With "pistons" at 2 (in review, 2026-12-19) they
    # drop out: the cost of keeping engine posts out. Decide with the week's data.
]


@pytest.mark.parametrize("text, points, in_feed", HAND_SCORED)
def test_hand_scored_posts(text, points, in_feed):
    assert det(text)[0] == points
    assert (det(text)[0] >= THRESHOLD) == in_feed


def test_whole_words_only():
    assert det("a cascade of errors")[0] == 0      # "cade" inside a word
    assert det("Joey went home")[0] == 0           # "joe" inside a word


def test_case_and_possessive():
    assert det("CADE'S step-back")[1] == {"cade": 2}
    assert det("Cade’s step-back")[1] == {"cade": 2}  # curly apostrophe


def test_each_phrase_counts_once():
    assert det("Pistons pistons PISTONS")[0] == 2


def test_full_name_not_double_counted():
    assert det("Cade Cunningham with the bucket")[1] == {"cade cunningham": 3}


def test_name_suffix_and_alias():
    assert det("Ron Holland block!")[1] == {"ron holland": 3}
    assert det("Ronald Holland with the steal")[1] == {"ronald holland": 3}


def test_hashtag_is_its_own_signal():
    assert det("big night #Pistons")[1] == {"#pistons": 3}


def test_detroit_basketball_beats_detroit():
    assert det("Deeetroit basketball baby")[1] == {"deeetroit": 3}
    assert det("Detroit basketball is back")[1] == {"detroit basketball": 3}


def test_nicknames():
    assert det("bball paul is a menace")[0] == 3        # permanent
    assert det("Woo with the layup")[0] == 2            # woo 1 + layup 1
    assert det("red velvet cupcakes")[0] == 1           # stays out
    assert det("Cade Icewood strikes again")[0] == 3
    assert det("Strokin’ Joe from deep")[0] == 4        # nickname 3 + game words 1


def test_language_filter():
    assert wanted_language(["en"]) and wanted_language(["en-US", "es"])
    assert wanted_language([]) and wanted_language(None)
    assert not wanted_language(["pt"])


def test_singular_piston():
    # "piston" removed and "pistons" 2 (2026-12-19, in review): engine talk stays out.
    assert det("a Piston for life")[0] == 0
    assert det("replaced the pistons and rings")[0] == 2
    assert det("Pistons win")[1] == {"pistons": 2, "win": 1}
    assert det("Detroit Pistons")[0] == 3


def test_lca_and_holland_need_help():
    assert det("life cycle assessment (LCA)")[1] == {"lca": 1}
    assert det("Pistons at LCA")[0] == 3
    assert det("trains across Holland")[0] == 0
    assert det("Ron Holland block!")[1] == {"ron holland": 3}


def test_approved_additions():
    assert det("Cunningham again")[1] == {"cunningham": 2}
    assert det("Little Ceasars Arena tonight")[0] == 3
    assert det("Harkless")[0] == 3 and det("Onyenso")[0] == 3


# --- All 30 teams ---------------------------------------------------------------------

def test_other_teams_score_with_their_own_words():
    result = score("Celtics up big")
    assert result["BOS"].points == 3 and "DET" not in result


def test_game_words_need_a_team_signal():
    assert score("halftime rebounds buzzer") == {}
    assert det("Detroit at halftime, 10 rebounds")[0] == 3   # city 1 + two game words
    assert det("12 PTS 8 REB 5 AST")[0] == 0


def test_every_team_gets_the_game_words_it_has_a_point_for():
    result = score("Pistons vs Celtics at halftime")
    assert result["DET"].points == 3 and result["BOS"].points == 4


def test_cities():
    assert score("Boston")["BOS"].points == 1
    assert score("Los Angeles traffic") == {} and score("New York pizza") == {}
    assert score("Brooklyn")["BKN"].points == 1


def test_everyday_team_names_need_their_city():
    assert score("the heat is unbearable")["MIA"].points == 1
    assert score("Miami Heat win")["MIA"].matched == {"miami heat": 3, "win": 1}
    assert score("LA Clippers")["LAC"].points == 3


def test_accents_are_ignored():
    assert score("Nikola Jokić").get("DEN").points == 3
    assert score("nikola jokic").get("DEN").points == 3


def test_longer_match_wins_across_teams():
    result = score("Jalen Brunson dropped 40")
    assert "DET" not in result               # "jalen" (Pistons 1) is inside the full name
    assert result["NYK"].matched == {"jalen brunson": 3}


def test_team_hashtags_and_nicknames():
    assert score("#DubNation")["GSW"].points == 3
    assert score("#MiamiHeat")["MIA"].points == 3
    assert score("Slim Reaper")["HOU"].points == 3
    assert score("the Joker")["DEN"].points == 1


def test_post_text_includes_link_card_and_alt_text():
    record = {
        "text": "New column 👇",
        "embed": {"$type": "app.bsky.embed.external",
                  "external": {"title": "Pistons' bench woes", "description": "A look"}},
    }
    text, extra = post_text(record)
    assert text == "New column 👇" and "bench woes" in extra
    quote = {"text": "", "embed": {"$type": "app.bsky.embed.recordWithMedia",
                                   "media": {"$type": "app.bsky.embed.images",
                                             "images": [{"alt": "Ausar dunking"}]}}}
    assert post_text(quote) == ("", "Ausar dunking")


def test_words_inside_links_dont_count():
    # An image link with "LCA" in its path, and Bluesky's shortened link text.
    assert score("chart: acb0a5d7.ssl.cf5.rackcdn.com/10108/LCA-2025.png") == {}
    assert score("recap www.espn.com/nba/game/_/pistons-celtics...") == {}
    assert score("read https://example.com/detroit-pistons-win") == {}
    # The words around a link still count.
    assert score("Pistons win, recap at www.espn.com/nba/x")["DET"].points == 3
