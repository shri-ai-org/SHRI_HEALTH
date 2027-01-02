"""The patient's "new item" email (patient_notifications.py; D81): what is queued, when nothing
is, and what the email may say. Synthetic IDs and addresses only."""

from __future__ import annotations

from datetime import timedelta
from types import SimpleNamespace
from typing import Any
from uuid import UUID, uuid4

import pytest

from app.core.errors import InternalError, ServiceUnavailable
from app.integration import patient_notifications as pn
from app.integration.worker import DeliveryError

PATIENT, ITEM = uuid4(), uuid4()


class Rows:
    def __init__(self, rows: list[Any]) -> None:
        self.rows = rows

    def first(self) -> Any:
        return self.rows[0] if self.rows else None

    def all(self) -> list[Any]:
        return self.rows


class FakeDb:
    """Answers each query by the SQL it was given."""

    def __init__(self, *, account: bool = True, address: Any = None) -> None:
        self.account, self.address = account, address
        self.queries: list[str] = []

    async def execute(self, statement: Any, params: dict[str, Any] | None = None) -> Rows:
        sql = str(statement)
        self.queries.append(sql)
        if "portal_account" in sql:
            return Rows([SimpleNamespace()] if self.account else [])
        if "patient_notification_email" in sql:
            return Rows([self.address] if self.address else [])
        raise AssertionError(sql)


def fake(**kwargs: Any) -> Any:
    return FakeDb(**kwargs)


@pytest.fixture
def queued(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    calls: list[dict[str, Any]] = []

    async def endpoint(db: Any, partner: str) -> UUID:
        assert partner == "notification"
        return uuid4()

    async def enqueue(db: Any, partner: str, message_type: str, payload: dict[str, Any],
                      idempotency_key: str, ordering_key: str | None = None) -> UUID:
        calls.append({"partner": partner, "type": message_type, "payload": payload,
                      "key": idempotency_key})
        return uuid4()

    monkeypatch.setattr(pn, "_endpoint", endpoint)
    monkeypatch.setattr(pn, "enqueue", enqueue)
    return calls


def on() -> Any:
    return SimpleNamespace(patient_notifications=True)


def off() -> Any:
    return SimpleNamespace(patient_notifications=False)


async def test_queues_ids_and_a_kind_only_keyed_by_the_item(queued: list[dict[str, Any]]) -> None:
    assert await pn.notify_patient(fake(), PATIENT, "result", ITEM, settings=on())
    assert queued == [{"partner": "notification", "type": "patient-new-item",
                       "payload": {"patientId": str(PATIENT), "kind": "result",
                                   "refId": str(ITEM)},
                       "key": f"notify:result:{ITEM}"}]


async def test_off_by_default_queues_nothing_and_reads_nothing(
        queued: list[dict[str, Any]]) -> None:
    db = fake()
    assert not await pn.notify_patient(db, PATIENT, "result", ITEM, settings=off())
    assert queued == [] and db.queries == []


async def test_the_setting_defaults_to_off() -> None:
    from app.core.settings.email import EmailFields
    assert EmailFields.model_fields["patient_notifications"].default is False


async def test_no_portal_account_queues_nothing(queued: list[dict[str, Any]]) -> None:
    assert not await pn.notify_patient(fake(account=False), PATIENT, "message", ITEM,
                                       settings=on())
    assert queued == []


async def test_a_reminder_never_reads_the_portal_account_table(
        queued: list[dict[str, Any]]) -> None:
    """Vimal on #864: shri_integration may not read admin.portal_account, and the reminders'
    function already answers only for an active account."""
    db = fake(account=False)
    assert await pn.notify_patient(db, PATIENT, "appointment-reminder", ITEM, settings=on(),
                                   account_checked=True)
    assert len(queued) == 1 and not any("portal_account" in q for q in db.queries)


@pytest.mark.parametrize("error", [ServiceUnavailable("none"), InternalError("several")])
async def test_no_single_connection_never_fails_the_write(
        monkeypatch: pytest.MonkeyPatch, queued: list[dict[str, Any]], error: Exception) -> None:
    async def endpoint(db: Any, partner: str) -> UUID:
        raise error

    monkeypatch.setattr(pn, "_endpoint", endpoint)
    assert not await pn.notify_patient(fake(), PATIENT, "result", ITEM, settings=on())
    assert queued == []


async def test_an_unknown_kind_is_a_programming_error(queued: list[dict[str, Any]]) -> None:
    with pytest.raises(ValueError):
        await pn.notify_patient(fake(), PATIENT, "lab-value", ITEM, settings=on())  # type: ignore[arg-type]


async def test_the_email_names_the_clinic_and_nothing_about_the_item() -> None:
    address = SimpleNamespace(address="patient@example.test", clinic_name="Sunrise Clinic")
    built = await pn.build_new_item(fake(address=address),
                                    {"patientId": str(PATIENT), "kind": "result",
                                     "refId": str(ITEM)})
    assert built["to"] == "patient@example.test"
    assert built["subject"] == "You have a new item in Shri-AI Health"
    assert "Sunrise Clinic" in built["text"]
    for leak in ("result", str(ITEM), str(PATIENT)):
        assert leak not in built["text"].lower() and leak not in built["subject"].lower()


async def test_no_address_is_permanent_never_retried() -> None:
    with pytest.raises(DeliveryError) as raised:
        await pn.build_new_item(fake(), {"patientId": str(PATIENT), "kind": "message",
                                           "refId": str(ITEM)})
    assert raised.value.code == "no-address" and raised.value.permanent


async def test_a_bad_payload_is_permanent() -> None:
    with pytest.raises(DeliveryError) as raised:
        await pn.build_new_item(fake(), {"kind": "message"})
    assert raised.value.code == "bad-payload" and raised.value.permanent


async def test_reminders_do_nothing_while_off() -> None:
    assert await pn.remind_due(off()) == pn.Reminded()


async def test_the_reminder_window_overlaps_so_an_hourly_run_misses_none() -> None:
    assert pn.REMIND_TO - pn.REMIND_FROM > timedelta(hours=1)


class FakeSessions:
    """The reminders' database: one clinic-less read, then one session per clinic."""

    def __init__(self, rows: list[Any], broken: set[UUID]) -> None:
        self.rows, self.broken = rows, broken
        self.committed: list[UUID] = []

    def sessions(self) -> Any:
        rows = self.rows

        class Plain:
            async def __aenter__(self) -> Any:
                return self

            async def __aexit__(self, *exc: Any) -> None:
                return None

            async def execute(self, statement: Any, params: Any = None) -> Rows:
                assert "appointments_to_remind" in str(statement)
                return Rows(rows)
        return Plain()

    def system_session(self, clinic: UUID) -> Any:
        outer = self

        class Session:
            async def __aenter__(self) -> Any:
                if clinic in outer.broken:
                    raise RuntimeError("connection lost")
                return self

            async def __aexit__(self, *exc: Any) -> None:
                return None

            async def commit(self) -> None:
                outer.committed.append(clinic)
        return Session()


async def test_one_clinics_failure_never_stops_the_others_and_the_run_fails(
        queued: list[dict[str, Any]], caplog: pytest.LogCaptureFixture) -> None:
    first, broken, last = uuid4(), uuid4(), uuid4()
    rows = [SimpleNamespace(tenant_id=c, appointment_id=uuid4(), patient_id=uuid4())
            for c in (first, broken, last)]
    db = FakeSessions(rows, {broken})
    run = await pn.remind_due(on(), database=db)  # type: ignore[arg-type]
    assert run == pn.Reminded(queued=2, failed_clinics=1)
    assert db.committed == [first, last] and len(queued) == 2
    assert str(broken) not in caplog.text and "connection lost" not in caplog.text


@pytest.mark.parametrize(("failed", "code"), [(0, 0), (1, 1)])
def test_the_job_exits_non_zero_when_a_clinic_failed(
        monkeypatch: pytest.MonkeyPatch, failed: int, code: int) -> None:
    async def run(settings: Any, **kwargs: Any) -> pn.Reminded:
        return pn.Reminded(queued=2, failed_clinics=failed)

    monkeypatch.setattr(pn, "remind_due", run)
    monkeypatch.setattr(pn, "get_settings", on)
    assert pn.main() == code
