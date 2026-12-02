"""Realistic invented names for the demo's 500 background patients (``demo.population()``).

Synthetic data only: each name is a common US given name joined to a common US surname by a
fixed rule, never a real person's record.

**The lists were written from memory.** They are plausible, and they are NOT copies of the
official lists they are modelled on:

- Given names: modelled on the Social Security Administration's "Popular Baby Names by decade"
  (https://www.ssa.gov/oact/babynames/decades/, public domain): about 50 common names per sex
  for each birth decade from the 1940s to the 2010s, so a name fits the patient's sex and age.
  Each is used with equal weight within its list.
- Surnames: modelled on the 2010 Census surname file ("Frequently Occurring Surnames from the
  2010 Census", https://www.census.gov/topics/population/genealogy/data/2010_surnames.html,
  public domain): 250 common US surnames, each with a rough weight (thousands of people), so
  common names come up more often. The weights are approximate.

The surnames of the people the demo shows (``RESERVED_SURNAMES``) are never drawn, so a
background patient is never taken for a relative of one.

A patient's name depends only on its number ``n`` (a SHA-256 of ``n``, never Python's
``hash()``, which changes per process), its sex and birth decade, and the names taken before it,
so every run gives every patient the same name. A name is refused, and the next one tried,
when it would be confusing on a demo screen (``Rules``).
"""
from __future__ import annotations

import bisect
import hashlib
import itertools
import unicodedata
from collections.abc import Iterable
from datetime import date

FEMALE, MALE = "female", "male"

#: (sex, decade of birth) -> given names, common in that decade (written from memory, after
#: the SSA's lists; not a copy of them).
GIVEN: dict[tuple[str, int], tuple[str, ...]] = {
    (FEMALE, 1940): (
        "Mary", "Linda", "Barbara", "Patricia", "Carol", "Sandra", "Nancy", "Sharon", "Judith",
        "Susan", "Betty", "Carolyn", "Margaret", "Shirley", "Judy", "Karen", "Donna",
        "Kathleen", "Joyce", "Dorothy", "Janet", "Diane", "Janice", "Joan", "Elizabeth",
        "Brenda", "Gloria", "Virginia", "Marilyn", "Martha", "Beverly", "Helen", "Bonnie",
        "Ruth", "Frances", "Jean", "Ann", "Phyllis", "Evelyn", "Alice", "Peggy", "Cheryl",
        "Catherine", "Rose", "Joanne", "Elaine", "Marie", "Anna", "Kathryn", "Connie"),
    (MALE, 1940): (
        "James", "Robert", "John", "William", "Richard", "David", "Charles", "Thomas", "Michael",
        "Ronald", "Larry", "Donald", "Joseph", "Gary", "George", "Kenneth", "Paul", "Edward",
        "Jerry", "Dennis", "Frank", "Daniel", "Raymond", "Roger", "Stephen", "Gerald", "Walter",
        "Harold", "Steven", "Douglas", "Lawrence", "Terry", "Wayne", "Arthur", "Jack", "Carl",
        "Henry", "Willie", "Bruce", "Joe", "Peter", "Billy", "Roy", "Ralph", "Anthony", "Jimmy",
        "Albert", "Bobby", "Eugene", "Fred"),
    (FEMALE, 1950): (
        "Mary", "Linda", "Patricia", "Susan", "Deborah", "Barbara", "Debra", "Karen", "Nancy",
        "Donna", "Cynthia", "Sandra", "Pamela", "Sharon", "Kathleen", "Carol", "Diane",
        "Brenda", "Cheryl", "Janet", "Elizabeth", "Kathy", "Margaret", "Janice", "Carolyn",
        "Denise", "Judy", "Rebecca", "Joyce", "Teresa", "Christine", "Catherine", "Shirley",
        "Judith", "Betty", "Beverly", "Lisa", "Laura", "Theresa", "Connie", "Ann", "Gloria",
        "Julie", "Gail", "Joan", "Paula", "Peggy", "Cindy", "Martha", "Wanda"),
    (MALE, 1950): (
        "James", "Michael", "Robert", "John", "David", "William", "Richard", "Thomas", "Mark",
        "Charles", "Steven", "Gary", "Joseph", "Donald", "Ronald", "Kenneth", "Paul", "Larry",
        "Daniel", "Stephen", "Dennis", "Timothy", "Edward", "Jeffrey", "George", "Gregory",
        "Kevin", "Douglas", "Terry", "Anthony", "Jerry", "Bruce", "Randy", "Brian", "Patrick",
        "Frank", "Raymond", "Steve", "Roger", "Danny", "Keith", "Scott", "Jeffery", "Jimmy",
        "Peter", "Craig", "Wayne", "Carl", "Rodney", "Russell"),
    (FEMALE, 1960): (
        "Lisa", "Mary", "Susan", "Karen", "Kimberly", "Patricia", "Linda", "Donna", "Michelle",
        "Cynthia", "Sandra", "Deborah", "Tammy", "Pamela", "Lori", "Laura", "Elizabeth",
        "Julie", "Brenda", "Jennifer", "Barbara", "Angela", "Sharon", "Debra", "Teresa", "Nancy",
        "Christine", "Cheryl", "Denise", "Kelly", "Tina", "Kathleen", "Melissa", "Robin", "Amy",
        "Diane", "Dawn", "Carol", "Tracy", "Kathy", "Rebecca", "Theresa", "Kim", "Rhonda",
        "Stephanie", "Cindy", "Janet", "Wendy", "Maria", "Michele"),
    (MALE, 1960): (
        "Michael", "David", "John", "James", "Robert", "Mark", "William", "Richard", "Thomas",
        "Jeffrey", "Steven", "Joseph", "Timothy", "Kevin", "Scott", "Brian", "Charles", "Paul",
        "Daniel", "Christopher", "Kenneth", "Anthony", "Gregory", "Ronald", "Donald", "Gary",
        "Stephen", "Eric", "Edward", "Douglas", "Todd", "Patrick", "George", "Keith", "Larry",
        "Matthew", "Terry", "Andrew", "Dennis", "Randy", "Jerry", "Peter", "Frank", "Craig",
        "Raymond", "Jeffery", "Bruce", "Rodney", "Mike", "Roger"),
    (FEMALE, 1970): (
        "Jennifer", "Amy", "Melissa", "Michelle", "Kimberly", "Lisa", "Angela", "Heather",
        "Stephanie", "Nicole", "Jessica", "Elizabeth", "Rebecca", "Kelly", "Mary", "Christina",
        "Amanda", "Julie", "Sarah", "Laura", "Shannon", "Christine", "Tammy", "Tracy", "Karen",
        "Dawn", "Susan", "Andrea", "Tina", "Patricia", "Cynthia", "Lori", "Rachel", "April",
        "Maria", "Wendy", "Kristen", "Stacy", "Crystal", "Carrie", "Danielle", "Monica",
        "Tiffany", "Erin", "Sandra", "Kristin", "Shelly", "Jamie", "Theresa", "Denise"),
    (MALE, 1970): (
        "Michael", "Christopher", "Jason", "David", "James", "John", "Robert", "Brian",
        "William", "Matthew", "Joseph", "Daniel", "Kevin", "Eric", "Jeffrey", "Richard", "Scott",
        "Mark", "Steven", "Thomas", "Timothy", "Anthony", "Charles", "Joshua", "Ryan", "Jeremy",
        "Paul", "Andrew", "Gregory", "Chad", "Kenneth", "Jonathan", "Stephen", "Shawn", "Aaron",
        "Adam", "Patrick", "Justin", "Sean", "Edward", "Todd", "Donald", "Ronald", "Benjamin",
        "Keith", "Bryan", "Gary", "Jose", "Nathan", "Douglas"),
    (FEMALE, 1980): (
        "Jessica", "Jennifer", "Amanda", "Ashley", "Sarah", "Stephanie", "Melissa", "Nicole",
        "Elizabeth", "Heather", "Tiffany", "Michelle", "Amber", "Megan", "Amy", "Rachel",
        "Kimberly", "Christina", "Lauren", "Crystal", "Brittany", "Rebecca", "Laura",
        "Danielle", "Emily", "Samantha", "Angela", "Erin", "Kelly", "Sara", "Lisa", "Katherine",
        "Andrea", "Jamie", "Mary", "Erica", "Courtney", "Kristen", "Shannon", "April", "Katie",
        "Lindsey", "Kristin", "Lindsay", "Christine", "Alicia", "Vanessa", "Maria", "Kathryn",
        "Allison"),
    (MALE, 1980): (
        "Michael", "Christopher", "Matthew", "Joshua", "David", "James", "Daniel", "Robert",
        "John", "Joseph", "Jason", "Justin", "Andrew", "Ryan", "William", "Brian", "Jonathan",
        "Brandon", "Nicholas", "Anthony", "Eric", "Adam", "Kevin", "Steven", "Thomas", "Timothy",
        "Kyle", "Richard", "Jeffrey", "Jeremy", "Benjamin", "Mark", "Aaron", "Charles", "Jacob",
        "Stephen", "Patrick", "Sean", "Zachary", "Nathan", "Dustin", "Paul", "Tyler", "Scott",
        "Gregory", "Travis", "Kenneth", "Jose", "Bryan", "Alexander"),
    (FEMALE, 1990): (
        "Jessica", "Ashley", "Emily", "Sarah", "Samantha", "Amanda", "Brittany", "Elizabeth",
        "Taylor", "Megan", "Hannah", "Kayla", "Lauren", "Stephanie", "Rachel", "Jennifer",
        "Nicole", "Alexis", "Victoria", "Amber", "Alyssa", "Courtney", "Danielle", "Rebecca",
        "Jasmine", "Brianna", "Katherine", "Alexandra", "Madison", "Morgan", "Melissa",
        "Michelle", "Kelsey", "Chelsea", "Anna", "Kimberly", "Tiffany", "Olivia", "Mary",
        "Christina", "Allison", "Abigail", "Sydney", "Haley", "Kaitlyn", "Sara", "Erin",
        "Shelby", "Natalie", "Maria"),
    (MALE, 1990): (
        "Michael", "Christopher", "Matthew", "Joshua", "Jacob", "Nicholas", "Andrew", "Daniel",
        "Tyler", "Joseph", "Brandon", "David", "James", "Ryan", "John", "Zachary", "Justin",
        "William", "Anthony", "Robert", "Jonathan", "Austin", "Alexander", "Kyle", "Kevin",
        "Thomas", "Cody", "Jordan", "Eric", "Benjamin", "Aaron", "Christian", "Samuel", "Dylan",
        "Steven", "Brian", "Jose", "Timothy", "Nathan", "Adam", "Richard", "Patrick", "Charles",
        "Sean", "Jason", "Cameron", "Jeremy", "Mark", "Stephen", "Jesse"),
    (FEMALE, 2000): (
        "Emily", "Madison", "Emma", "Olivia", "Hannah", "Abigail", "Isabella", "Ashley",
        "Samantha", "Elizabeth", "Alexis", "Sarah", "Grace", "Alyssa", "Sophia", "Lauren",
        "Brianna", "Kayla", "Natalie", "Anna", "Jessica", "Taylor", "Chloe", "Hailey", "Ava",
        "Jasmine", "Sydney", "Victoria", "Ella", "Mia", "Morgan", "Julia", "Kaitlyn", "Rachel",
        "Katherine", "Megan", "Alexandra", "Jennifer", "Destiny", "Allison", "Savannah", "Haley",
        "Mackenzie", "Brooke", "Maria", "Nicole", "Makayla", "Trinity", "Kylie", "Kaylee"),
    (MALE, 2000): (
        "Jacob", "Michael", "Joshua", "Matthew", "Daniel", "Christopher", "Andrew", "Ethan",
        "Joseph", "William", "Anthony", "David", "Alexander", "Nicholas", "Ryan", "Tyler",
        "James", "John", "Jonathan", "Noah", "Brandon", "Christian", "Dylan", "Samuel",
        "Benjamin", "Nathan", "Zachary", "Logan", "Justin", "Gabriel", "Jose", "Austin", "Kevin",
        "Elijah", "Caleb", "Robert", "Thomas", "Jordan", "Cameron", "Jack", "Hunter", "Jackson",
        "Angel", "Isaiah", "Evan", "Isaac", "Luke", "Mason", "Jason", "Gavin"),
    (FEMALE, 2010): (
        "Emma", "Olivia", "Sophia", "Isabella", "Ava", "Mia", "Abigail", "Emily", "Madison",
        "Charlotte", "Elizabeth", "Amelia", "Evelyn", "Ella", "Chloe", "Harper", "Avery",
        "Sofia", "Grace", "Addison", "Victoria", "Lily", "Natalie", "Aubrey", "Lillian", "Zoey",
        "Hannah", "Layla", "Brooklyn", "Scarlett", "Zoe", "Camila", "Samantha", "Riley", "Leah",
        "Aria", "Savannah", "Audrey", "Anna", "Allison", "Gabriella", "Claire", "Hailey",
        "Penelope", "Aaliyah", "Sarah", "Nevaeh", "Kaylee", "Stella", "Mila"),
    (MALE, 2010): (
        "Noah", "Liam", "Jacob", "William", "Mason", "Ethan", "Michael", "Alexander", "James",
        "Elijah", "Benjamin", "Daniel", "Aiden", "Logan", "Jayden", "Matthew", "Lucas", "David",
        "Jackson", "Joseph", "Anthony", "Samuel", "Joshua", "Gabriel", "Andrew", "John",
        "Christopher", "Oliver", "Dylan", "Carter", "Isaac", "Luke", "Henry", "Owen", "Ryan",
        "Nathan", "Wyatt", "Caleb", "Sebastian", "Jack", "Christian", "Jonathan", "Julian",
        "Landon", "Levi", "Isaiah", "Hunter", "Aaron", "Charles", "Thomas"),
}
FIRST_DECADE, LAST_DECADE = 1940, 2010

#: 250 common US surnames with rough weights in thousands of people (written from memory,
#: after the 2010 Census surname file; not a copy of it).
SURNAMES: tuple[tuple[str, int], ...] = (
    ("Smith", 2443), ("Johnson", 1933), ("Williams", 1625), ("Brown", 1437), ("Jones", 1425),
    ("Garcia", 1166), ("Miller", 1161), ("Davis", 1116), ("Rodriguez", 1095),
    ("Martinez", 1060), ("Hernandez", 1043), ("Lopez", 875), ("Gonzalez", 841),
    ("Wilson", 802), ("Anderson", 784), ("Thomas", 756), ("Taylor", 751), ("Moore", 724),
    ("Jackson", 708), ("Martin", 703), ("Lee", 693), ("Perez", 682), ("Thompson", 665),
    ("White", 660), ("Harris", 624), ("Sanchez", 613), ("Clark", 563), ("Ramirez", 557),
    ("Lewis", 532), ("Robinson", 530), ("Walker", 523), ("Young", 484), ("Allen", 483),
    ("King", 465), ("Wright", 459), ("Scott", 440), ("Torres", 438), ("Nguyen", 438),
    ("Hill", 435), ("Flores", 434), ("Green", 430), ("Adams", 428), ("Nelson", 425),
    ("Baker", 420), ("Hall", 407), ("Rivera", 391), ("Campbell", 386), ("Mitchell", 384),
    ("Carter", 377), ("Roberts", 377), ("Gomez", 366), ("Phillips", 351), ("Evans", 343),
    ("Turner", 335), ("Diaz", 335), ("Parker", 330), ("Cruz", 324), ("Edwards", 322),
    ("Collins", 318), ("Reyes", 317), ("Stewart", 312), ("Morris", 304), ("Morales", 303),
    ("Murphy", 302), ("Cook", 302), ("Rogers", 300), ("Gutierrez", 296), ("Ortiz", 293),
    ("Morgan", 290), ("Cooper", 289), ("Peterson", 286), ("Bailey", 284), ("Reed", 280),
    ("Kelly", 279), ("Howard", 274), ("Ramos", 272), ("Kim", 271), ("Cox", 269),
    ("Ward", 269), ("Richardson", 268), ("Watson", 265), ("Brooks", 264), ("Chavez", 262),
    ("Wood", 261), ("James", 259), ("Bennett", 252), ("Gray", 251), ("Mendoza", 250),
    ("Ruiz", 249), ("Hughes", 249), ("Price", 248), ("Alvarez", 248), ("Castillo", 245),
    ("Sanders", 243), ("Patel", 242), ("Myers", 238), ("Long", 238), ("Ross", 236),
    ("Foster", 233), ("Jimenez", 233), ("Powell", 231), ("Jenkins", 230), ("Perry", 230),
    ("Russell", 230), ("Sullivan", 228), ("Bell", 227), ("Coleman", 224), ("Butler", 223),
    ("Henderson", 222), ("Barnes", 221), ("Gonzales", 220), ("Fisher", 219), ("Vasquez", 218),
    ("Simmons", 217), ("Romero", 216), ("Jordan", 215), ("Patterson", 214),
    ("Alexander", 214), ("Hamilton", 212), ("Graham", 211), ("Reynolds", 210),
    ("Griffin", 210), ("Wallace", 209), ("Moreno", 208), ("West", 206), ("Cole", 205),
    ("Hayes", 205), ("Bryant", 204), ("Herrera", 203), ("Gibson", 203), ("Ellis", 202),
    ("Tran", 202), ("Medina", 201), ("Aguilar", 200), ("Stevens", 199), ("Murray", 199),
    ("Ford", 198), ("Castro", 197), ("Marshall", 197), ("Owens", 196), ("Harrison", 196),
    ("Fernandez", 196), ("McDonald", 195), ("Woods", 193), ("Washington", 193),
    ("Kennedy", 192), ("Wells", 190), ("Vargas", 190), ("Henry", 189), ("Chen", 188),
    ("Freeman", 188), ("Webb", 187), ("Tucker", 186), ("Guzman", 186), ("Burns", 185),
    ("Crawford", 184), ("Olson", 183), ("Simpson", 182), ("Porter", 182), ("Hunter", 181),
    ("Gordon", 180), ("Mendez", 180), ("Silva", 179), ("Shaw", 179), ("Snyder", 178),
    ("Mason", 177), ("Dixon", 176), ("Munoz", 175), ("Hunt", 175), ("Hicks", 174),
    ("Holmes", 174), ("Palmer", 173), ("Wagner", 172), ("Black", 171), ("Robertson", 171),
    ("Boyd", 170), ("Rose", 169), ("Stone", 169), ("Salazar", 168), ("Fox", 168),
    ("Warren", 167), ("Mills", 167), ("Meyer", 166), ("Rice", 165), ("Schmidt", 165),
    ("Garza", 165), ("Daniels", 164), ("Ferguson", 163), ("Nichols", 163), ("Stephens", 162),
    ("Soto", 162), ("Weaver", 161), ("Ryan", 160), ("Gardner", 160), ("Payne", 159),
    ("Grant", 158), ("Dunn", 158), ("Kelley", 157), ("Spencer", 157), ("Hawkins", 156),
    ("Arnold", 155), ("Pierce", 155), ("Vazquez", 154), ("Hansen", 154), ("Peters", 153),
    ("Santos", 152), ("Hart", 152), ("Bradley", 151), ("Knight", 151), ("Elliott", 150),
    ("Cunningham", 150), ("Duncan", 149), ("Armstrong", 149), ("Hudson", 148),
    ("Carroll", 148), ("Lane", 147), ("Riley", 147), ("Andrews", 146), ("Alvarado", 146),
    ("Ray", 145), ("Delgado", 145), ("Berry", 144), ("Perkins", 144), ("Hoffman", 143),
    ("Johnston", 143), ("Matthews", 142), ("Pena", 142), ("Richards", 141),
    ("Contreras", 141), ("Willis", 140), ("Carpenter", 140), ("Lawrence", 139),
    ("Sandoval", 139), ("Guerrero", 138), ("George", 138), ("Chapman", 137), ("Rios", 137),
    ("Estrada", 136), ("Ortega", 136), ("Watkins", 135), ("Greene", 135), ("Nunez", 134),
    ("Wheeler", 134), ("Valdez", 133), ("Harper", 133), ("Burke", 132), ("Larson", 132),
    ("Santiago", 131), ("Maldonado", 131), ("Morrison", 130),
)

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


def decade(born: date) -> int:
    """The birth decade whose list names this patient (the nearest listed one)."""
    return min(max(born.year // 10 * 10, FIRST_DECADE), LAST_DECADE)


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


#: Surnames never given to a background patient: those of everyone the demo shows by name,
#: so no background patient looks like their relative or turns up when one is searched by
#: surname. The demo staff and providers (app.db.seed.demo DEMO_USERS, starter.PROVIDERS), the
#: 11 shown patients (demo.SHOWN_PATIENTS), and the history-search patients of demo pack 2
#: (#517). A new named person's surname is added here; a test checks the seeded ones are.
RESERVED_SURNAMES = frozenset({
    # demo staff and providers, and the portal patient
    "Bennett", "Reyes", "Tran", "Mitchell", "Price", "Greene", "Okafor",
    # demo pack 2's history-search patients (#517)
    "Foster", "Ortiz", "Hughes", "Wallace", "Russell", "Coleman", "Simmons",
    # the 11 shown patients
    "Miller", "Thompson", "Wilson", "Davis", "Nguyen", "Gonzalez", "Carter", "Brooks",
    "Ramirez", "Chen", "Johnson",
})
#: What the background patients' surnames are drawn from: SURNAMES without the reserved ones.
DRAWN_SURNAMES = tuple((s, c) for s, c in SURNAMES if s not in RESERVED_SURNAMES)
_TOTAL = sum(count for _, count in DRAWN_SURNAMES)
_CUMULATIVE = tuple(itertools.accumulate(count for _, count in DRAWN_SURNAMES))


def candidate(n: int, sex: str, born: date, attempt: int) -> tuple[str, str]:
    """Patient n's ``attempt``-th (given, family): a given name of its sex and birth decade,
    a surname by its weight, never a reserved one."""
    given = GIVEN[(sex, decade(born))]
    surname = bisect.bisect_right(_CUMULATIVE, _draw(n, attempt, "family") % _TOTAL)
    return given[_draw(n, attempt, "given") % len(given)], DRAWN_SURNAMES[surname][0]


class Rules:
    """What a generated name must not be, given everyone else the seed names.

    ``named``: the named patients' (given, family): no generated name may be a possible
    duplicate of one (the duplicate check's rule, applied whatever the birth date or phone) or
    be found by typing one's full name in patient search (each word starts one of the names).
    ``reserved``: every other full name the seed writes (contacts, staff, providers).
    """

    def __init__(self, named: Iterable[tuple[str, str]], reserved: Iterable[str]) -> None:
        self.named = tuple((normalize(g), normalize(f)) for g, f in named)
        self.reserved = frozenset(normalize(r) for r in reserved) | {
            g + f for g, f in self.named}
        self.taken: set[tuple[str, date]] = set()

    def allows(self, given: str, family: str, born: date) -> bool:
        g, f = normalize(given), normalize(family)
        if g == f or g in TEAM or f in TEAM or f"{g} {f}" in FAMOUS or g + f in self.reserved:
            return False
        if (f"{given} {family}", born) in self.taken:
            return False
        for named_g, named_f in self.named:
            if within_one_edit(f, named_f) and within_one_edit(g, named_g):
                return False            # registration would warn of a possible duplicate
            if all(g.startswith(w) or f.startswith(w) for w in (named_g, named_f)):
                return False            # searching the named patient would find this one too
        return True

    def take(self, n: int, sex: str, born: date) -> tuple[str, str]:
        """Patient n's name: the first candidate the rules allow, then marked taken."""
        for attempt in itertools.count():
            given, family = candidate(n, sex, born, attempt)
            if self.allows(given, family, born):
                self.taken.add((f"{given} {family}", born))
                return given, family
        raise AssertionError("unreachable")   # pragma: no cover
