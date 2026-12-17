"""Tests for feed/scoring.py.

The first seven cases are real posts the owner hand-scored on 2026-12-17
(README.md, "Word analysis"). Run with: .venv/bin/python -m pytest
"""

import pytest

from feed.scoring import THRESHOLD, score, wanted_language

# (post text, expected points, in the feed?)
HAND_SCORED = [
    ("In quarter-sawn oak, ray fleck shows clearest on the broad face", 0, False),
    ("O Senado aprovou projeto que regulamenta as big techs. O Cade fiscalizará o setor", 2, False),
    ("and joe rogan interviews are the lincoln-douglas debates", 1, False),
    ("I want to know why were often so weak in the first quarter.", 0, False),
    ("Love Ron. Hope he sticks.", 1, False),
    ("I hope we can shock the world and peel off Siakam at the deadline. "
     "He is a dream fit for the Pistons (or really any team lol)", 3, True),
    ("Pistons might be lucky they aren't scheduled to play Sunday or Monday..", 3, True),
]


@pytest.mark.parametrize("text, points, in_feed", HAND_SCORED)
def test_hand_scored_posts(text, points, in_feed):
    result = score(text)
    assert result.points == points
    assert (result.points >= THRESHOLD) == in_feed


def test_whole_words_only():
    assert score("a cascade of errors").points == 0      # "cade" inside a word
    assert score("Joey went home").points == 0           # "joe" inside a word


def test_case_and_possessive():
    assert score("CADE'S step-back").matched == {"cade": 2}
    assert score("Cade’s step-back").matched == {"cade": 2}  # curly apostrophe


def test_each_phrase_counts_once():
    assert score("Pistons pistons PISTONS").points == 3


def test_full_name_not_double_counted():
    result = score("Cade Cunningham with the bucket")
    assert result.matched == {"cade cunningham": 3}


def test_name_suffix_and_alias():
    assert score("Ron Holland block!").matched == {"ron holland": 3}
    assert score("Ronald Holland with the steal").matched == {"ronald holland": 3}


def test_hashtag_is_its_own_signal():
    assert score("big night #Pistons").matched == {"#pistons": 3}


def test_detroit_basketball_beats_detroit():
    assert score("Deeetroit basketball baby").matched == {"deeetroit": 3}
    assert score("Detroit basketball is back").matched == {"detroit basketball": 3}


def test_nicknames():
    assert score("bball paul is a menace").points == 3        # permanent
    assert score("Woo with the layup").points == 2            # woo 1 + layup 1
    assert score("red velvet cupcakes").points == 1           # stays out


def test_language_filter():
    assert wanted_language(["en"]) and wanted_language(["en-US", "es"])
    assert wanted_language([]) and wanted_language(None)
    assert not wanted_language(["pt"])


def test_singular_piston():
    assert score("a Piston for life").matched == {"piston": 3}
    assert score("Pistons win").matched == {"pistons": 3}   # plural doesn't also count as singular
