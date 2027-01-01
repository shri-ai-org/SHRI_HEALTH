"""Names for the demo's 500 background patients (``demo.population()``), without digits.

Synthetic data only. Vimal's decision (D112 as amended, #85 7368264912 (a)): the background
patients keep the names they were generated with, **with the digits stripped**
("Avery401 Brightwater118" becomes "Avery Brightwater"), and names stay **unique within the
clinic**. The generated names come from 20 invented given names and 20 invented family names
(``STEM_GIVEN``, ``STEM_FAMILY``, unchanged from the digit era), which is 400 pairs for 500
patients, so stripping alone repeats names. A repeat, or a name the rules below refuse, takes
the next candidate from extended pools of the same invented style (``EXTRA_GIVEN``,
``EXTRA_FAMILY``, written for this seed; not taken from any official list), chosen by a SHA-256
of the patient's number ``n`` (never Python's per-process ``hash()``). So every run gives every
patient the same name.

The given names are unisex, so a name never contradicts a patient's sex.
"""
from __future__ import annotations

import hashlib
import itertools
import unicodedata
from collections.abc import Iterable

#: The stems the generated names were drawn from (the digit-era ``demo._GIVEN`` and
#: ``demo._FAMILY``), in the same order: ``population()`` draws an index into each.
STEM_GIVEN = ("Avery", "Jordan", "Riley", "Morgan", "Casey", "Quinn", "Rowan", "Sage", "Emery",
              "Harper", "Reese", "Dakota", "Skyler", "Finley", "Hayden", "Kendall", "Marlowe",
              "Oakley", "Peyton", "Tatum")
STEM_FAMILY = ("Abernathy", "Brightwater", "Castellan", "Dunmore", "Elsworth", "Fairbanks",
               "Greystone", "Halloway", "Ironwood", "Juniper", "Kingsley", "Lockridge",
               "Merriweather", "Northcott", "Oakhurst", "Pemberton", "Quillfeather",
               "Ravensworth", "Stonebridge", "Thistlewood")
#: More names of the same invented style, used only when a stripped name repeats or is refused.
EXTRA_GIVEN = ("Arden", "Blake", "Cameron", "Drew", "Ellis", "Emerson", "Jamie", "Jesse", "Kai",
               "Lane", "Logan", "Parker", "Reagan", "River", "Sawyer", "Shiloh", "Spencer",
               "Sutton", "Teagan", "Wren")
EXTRA_FAMILY = ("Ashcombe", "Blackthorn", "Calloway", "Darrowby", "Edgecombe", "Fenwick",
                "Glenhaven", "Hartwell", "Kettering", "Larkspur", "Millbrook", "Northwood",
                "Oakridge", "Penhallow", "Quarrington", "Rookwood", "Silverton", "Thornbury",
                "Underhill", "Westbrook")
POOL_GIVEN = STEM_GIVEN + EXTRA_GIVEN
POOL_FAMILY = STEM_FAMILY + EXTRA_FAMILY

#: Full names never given: famous people's, and placeholder names that read as fake.
FAMOUS = frozenset({
    "andrew jackson", "ashley simpson", "chris brown", "chris evans", "christopher evans",
    "elizabeth taylor", "emma stone", "george bush", "george washington", "james brown",
    "james madison", "james monroe", "james taylor", "jane doe", "jane smith", "jennifer hudson",
    "jennifer lopez", "jessica simpson", "jimmy carter", "john adams", "john doe",
    "john kennedy", "john smith", "kevin hart", "kevin james", "mary smith", "michael jackson",
    "michael johnson", "michael jordan", "michael phelps", "michael scott", "robert johnson",
    "ryan reynolds", "thomas jefferson", "william clark",
})
#: The team's and the demo audience's first names: never part of a generated name.
TEAM = frozenset({"anand", "minalini", "rajesh", "sena", "thulasi", "vimal"})

#: Surnames never given to a background patient: those of everyone the demo shows by name,
#: so no background patient looks like their relative or turns up when one is searched by
#: surname. The demo staff and providers (app.db.seed.demo DEMO_USERS, starter.PROVIDERS), the
#: 11 shown patients (demo.SHOWN_PATIENTS), the history-search patients of demo pack 2 (#517),
#: the stroke patients (#635), the brain-bleed patients (``bleeds.py``) and the ischemic stroke and
#: breast cancer patients (``breast_stroke.py``) and the lung cancer patients (``lung.py``). A new
#: named person's
#: surname is added here; a test checks the seeded ones are.
RESERVED_SURNAMES = frozenset({
    # demo staff and providers, and the portal patient
    "Bennett", "Reyes", "Tran", "Mitchell", "Price", "Greene", "Okafor", "Bradley", "Sullivan",
    # demo pack 2's history-search patients (#517)
    "Foster", "Ortiz", "Hughes", "Wallace", "Russell", "Coleman", "Simmons",
    # the 11 shown patients
    "Miller", "Thompson", "Wilson", "Davis", "Nguyen", "Gonzalez", "Carter", "Brooks",
    "Ramirez", "Chen", "Johnson",
    # the stroke patients (#635, seed/stroke.py)
    "Whitaker", "Haskins", "Harrington",
    # the brain-bleed patients (PR #870's chart spec, seed/bleeds.py)
    "Delaney", "Ashworth", "Lindqvist", "Kowalski", "Adeyemi", "Marchetti", "Hadley", "Barrett",
    "Ferrante",
    # the ischemic stroke and breast cancer patients (PR #870's chart spec, seed/breast_stroke.py)
    "Vandermeer", "Rosenthal", "Hendricks", "Salcedo",
    # the lung cancer patients (PR #870's chart spec section 7, seed/lung.py)
    "Hartigan", "Pomeroy", "Brannigan", "Deshpande",
})


def normalize(text: str) -> str:
    """Lower case, accents dropped, letters only (as registration's duplicate check compares)."""
    return "".join(c for c in unicodedata.normalize("NFKD", text).casefold() if c.isalpha())


def within_one_edit(a: str, b: str) -> bool:
    """True when a and b are equal or one insertion, deletion or substitution apart."""
    if abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        return sum(x != y for x, y in zip(a, b, strict=True)) <= 1
    short, long_ = sorted((a, b), key=len)
    return any(long_[:i] + long_[i + 1:] == short for i in range(len(long_)))


def _draw(n: int, attempt: int, part: str) -> int:
    digest = hashlib.sha256(f"shri-demo-population:{n}:{attempt}:{part}".encode()).digest()
    return int.from_bytes(digest[:8], "big")


def candidate(n: int, given_stem: int, family_stem: int, attempt: int) -> tuple[str, str]:
    """Patient n's ``attempt``-th (given, family). Attempt 0 is the generated name with its
    digits stripped (the stems the random stream picked); later attempts come from the pools."""
    if attempt == 0:
        return STEM_GIVEN[given_stem], STEM_FAMILY[family_stem]
    return (POOL_GIVEN[_draw(n, attempt, "given") % len(POOL_GIVEN)],
            POOL_FAMILY[_draw(n, attempt, "family") % len(POOL_FAMILY)])


class Rules:
    """What a background patient's name must not be, given everyone else the seed names.

    ``named``: the named patients' (given, family): no background name may be a possible
    duplicate of one (the duplicate check's rule, applied whatever the birth date or phone) or
    be found by typing one's full name in patient search (each word starts one of the names).
    ``reserved``: every other full name the seed writes (contacts, staff, providers).
    A full name is used once in the clinic (``taken``).
    """

    def __init__(self, named: Iterable[tuple[str, str]], reserved: Iterable[str]) -> None:
        self.named = tuple((normalize(g), normalize(f)) for g, f in named)
        self.reserved = frozenset(normalize(r) for r in reserved) | {
            g + f for g, f in self.named}
        self.taken: set[str] = set()

    def allows(self, given: str, family: str) -> bool:
        g, f = normalize(given), normalize(family)
        if g == f or g in TEAM or f in TEAM or f"{g} {f}" in FAMOUS or g + f in self.reserved:
            return False
        if family in RESERVED_SURNAMES or g + f in self.taken:
            return False
        for named_g, named_f in self.named:
            if within_one_edit(f, named_f) and within_one_edit(g, named_g):
                return False            # registration would warn of a possible duplicate
            if all(g.startswith(w) or f.startswith(w) for w in (named_g, named_f)):
                return False            # searching the named patient would find this one too
        return True

    def take(self, n: int, given_stem: int, family_stem: int) -> tuple[str, str]:
        """Patient n's name: the first candidate the rules allow, then marked taken."""
        for attempt in itertools.count():
            given, family = candidate(n, given_stem, family_stem, attempt)
            if self.allows(given, family):
                self.taken.add(normalize(given) + normalize(family))
                return given, family
        raise AssertionError("unreachable")   # pragma: no cover
