"""The telehealth module builds the five video-visit operations (D134; #635 W1): four on the
staff side (scheduling.yaml, x-owner thulasi) and the patient's join (portal.yaml)."""

from app.modules.patients.tests.contract_routes import progress_problems

MODULE = "telehealth"

VIDEO = frozenset({"startVideoVisit", "getVideoVisit", "joinVideoVisit", "endVideoVisit",
                   "joinMyVideoVisit"})
PENDING: frozenset[str] = frozenset()


def test_video_visit_operations_are_built() -> None:
    assert progress_problems(MODULE, VIDEO, PENDING) == []
