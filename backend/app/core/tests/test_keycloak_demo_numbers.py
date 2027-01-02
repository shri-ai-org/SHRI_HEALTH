"""D147 (2): the demo patients' sign-in accounts carry the mobile numbers on their charts.

infra/keycloak/reset-demo-users.sh sets each demo patient's `mobile_number` (E.164 digits) so
the patient can sign in with the number on the chart; the seed's charts (app/db/seed/demo.py)
are the source. This keeps the two equal, as the email domain test does for the emails. No
database or Keycloak needed; the numbers are fictional (555-01xx).
"""

import re
from pathlib import Path

from app.core.portal_demo_sign_in import normalize_mobile
from app.db.seed import demo

SCRIPT = Path(__file__).resolve().parents[4] / "infra" / "keycloak" / "reset-demo-users.sh"


def _script_numbers() -> dict[str, str]:
    """first name -> digits, from the script's mobile_numbers call."""
    call = re.search(r"^    mobile_numbers shri-patients \\\n((?:.*\\\n)*.*\n)", SCRIPT.read_text(),
                     re.MULTILINE)
    assert call, "reset-demo-users.sh has no mobile_numbers call for shri-patients"
    rows = re.findall(r'"\$\w+" \S+ "\S+" (\S+) \S+ ([0-9]+)', call[1])
    return dict(rows)


def test_every_demo_account_has_its_charts_mobile_number() -> None:
    numbers = _script_numbers()
    assert set(numbers) == {"Hannah", "Linda", "James", "Maria"}
    charts = {p.given: p.phone for p in demo.PATIENTS if p.given in numbers}
    assert set(charts) == set(numbers)
    for given, digits in numbers.items():
        assert digits == normalize_mobile(charts[given]), f"{given}'s number differs from the chart"


def test_the_numbers_are_fictional_and_distinct() -> None:
    numbers = list(_script_numbers().values())
    assert len(set(numbers)) == len(numbers)
    assert all(re.fullmatch(r"1[0-9]{3}55501[0-9]{2}", n) for n in numbers)
