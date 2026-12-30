"""Lenient answers for person-named reactions."""

from __future__ import annotations

import pytest

from backend.modules.quiz.name_match import AMBIGUOUS, RIGHT, WRONG, Reaction, judge

DECK = {
    "buchwald": ["Buchwald–Hartwig Amination", "布赫瓦尔德-哈特维希胺化"],
    "claisen-c": ["Claisen Condensation", "Claisen 缩合"],
    "claisen-r": ["Claisen Rearrangement"],
    "stille": ["Stille Coupling"],
    "kelly": ["Stille–Kelly Reaction"],
    "darzens": ["Darzens Condensation", "达尔岑缩合"],
    "alder": ["Alder Ene Reaction"],
    "aldol": ["Aldol Condensation", "羟醛缩合"],
    "criegee": ["Criegee’s Glycol Cleavage"],
    "horner": ["Horner–Wadsworth–Emmons Reaction"],
    "prevost": ["Prévost trans-Dihydroxylation"],
    "paal-furan": ["Paal–Knorr Furan Synthesis"],
    "paal-pyrrole": ["Paal–Knorr Pyrrole Synthesis"],
    "cbs": ["Corey–Bakshi–Shibata (CBS) Reduction"],
    "heck": ["Heck Reaction"],
}
REACTIONS = {key: Reaction(names) for key, names in DECK.items()}


@pytest.mark.parametrize(
    ("card", "typed", "expected"),
    [
        # case, accents, apostrophes, dashes, spaces, order
        ("buchwald", "buchwald hartwig amination", RIGHT),
        ("buchwald", "Hartwig-Buchwald", RIGHT),
        ("buchwald", "BUCHWALD—HARTWIG", RIGHT),
        ("criegee", "Criegee glycol cleavage", RIGHT),
        ("criegee", "criegees glycol cleavage", RIGHT),
        ("prevost", "Prevost trans dihydroxylation", RIGHT),
        # type words left out or replaced by "reaction"
        ("buchwald", "Buchwald-Hartwig", RIGHT),
        ("buchwald", "Buchwald-Hartwig reaction", RIGHT),
        ("buchwald", "Buchwald-Hartwig cross-coupling", WRONG),
        ("darzens", "darzens", RIGHT),
        ("darzens", "达尔岑", RIGHT),
        ("darzens", "达尔岑反应", RIGHT),
        ("buchwald", "布赫瓦尔德-哈特维希", RIGHT),
        ("buchwald", "哈特维希胺化反应", RIGHT),
        # one person of several
        ("buchwald", "Buchwald", RIGHT),
        ("buchwald", "hartwig amination", RIGHT),
        ("horner", "Emmons", RIGHT),
        ("cbs", "CBS", RIGHT),
        ("cbs", "Corey reduction", RIGHT),
        # could mean another reaction
        ("claisen-c", "Claisen", AMBIGUOUS),
        ("claisen-r", "claisen reaction", AMBIGUOUS),
        ("claisen-c", "Claisen condensation", RIGHT),
        ("claisen-c", "claisen 缩合", RIGHT),
        ("claisen-r", "Claisen rearrangement", RIGHT),
        ("kelly", "Stille", AMBIGUOUS),
        ("kelly", "Stille coupling", WRONG),
        ("kelly", "Kelly", RIGHT),
        ("stille", "Stille", AMBIGUOUS),
        ("stille", "Stille coupling", RIGHT),
        ("paal-furan", "Paal-Knorr", AMBIGUOUS),
        ("paal-furan", "Paal furan", RIGHT),
        ("paal-furan", "Paal-Knorr pyrrole", WRONG),
        ("claisen-c", "Claisen rearrangement", WRONG),
        # a different type of reaction
        ("darzens", "Darzens rearrangement", WRONG),
        ("darzens", "达尔岑重排", WRONG),
        # small typos in long names only, never into another reaction
        ("buchwald", "Buchwld", RIGHT),
        ("darzens", "Darzen", RIGHT),
        ("heck", "Hech", WRONG),
        ("claisen-c", "Clasen", AMBIGUOUS),
        # names that are not persons
        ("alder", "alder ene", RIGHT),
        ("alder", "Alder", WRONG),
        ("aldol", "aldol", RIGHT),
        ("aldol", "羟醛", RIGHT),
        ("aldol", "Heck", WRONG),
        ("aldol", "reaction", WRONG),
        ("aldol", "  ", WRONG),
    ],
)
def test_judge(card: str, typed: str, expected: str) -> None:
    others = [r for key, r in REACTIONS.items() if key != card]
    assert judge(typed, REACTIONS[card], others) == expected


def test_typo_tolerance_can_be_switched_off() -> None:
    assert judge("Buchwld", REACTIONS["buchwald"], [], typo=False) == WRONG


@pytest.mark.parametrize(
    ("name", "typed"),
    [
        ("Ireland–Claisen (Silyl Ketene Acetal) Rearrangement", "Ireland–Claisen (Silyl Ketene Acetal) Rearrangement"),
        ("Ireland–Claisen (Silyl Ketene Acetal) Rearrangement", "ireland claisen silyl ketene acetal rearrangement"),
        ("Ireland–Claisen (Silyl Ketene Acetal) Rearrangement", "Ireland-Claisen"),
        ("Corey–Bakshi–Shibata (CBS) Reduction", "Corey-Bakshi-Shibata (CBS) reduction"),
        ("Negishi Cross-Coupling Reaction", "Negishi"),
        ("Negishi Cross-Coupling Reaction", "negishi coupling"),
        ("Negishi Cross-Coupling Reaction", "Negishi cross-coupling"),
    ],
)
def test_brackets_and_hyphenated_type_words(name: str, typed: str) -> None:
    assert judge(typed, Reaction([name]), []) == RIGHT
