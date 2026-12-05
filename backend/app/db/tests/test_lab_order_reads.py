"""Migration 0035: the partner worker reads what the LabOrder needs (the order's test, its lab and
the note to the performer), in its clinic only, and changes none of it (Thulasi on #85). Of the
clinic's notes it sees only those on orders (integration_order_notes_only, Thulasi's review).

The worker runs as shri_integration (SET ROLE from the superuser URL, see conftest.py) in the
clinic of the message it sends, as core's system_session sets it. Synthetic data only.
"""
from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from pydantic import SecretStr
from sqlalchemy import Engine, create_engine, text
from sqlalchemy.pool import NullPool

from app.core.config import Settings
from app.core.db import Database
from app.db.models import MAPPERS, systems
from app.db.tests import builders as b
from app.db.tests.conftest import (
    SKIP_WITHOUT_DATABASE,
    TEST_DATABASE_URL,
    make_tenant,
    open_session,
    switch_to_role,
    sync_url,
)
from app.db.tests.test_db_rules import fails
from app.modules.orders import order_repository

pytestmark = [pytest.mark.db, SKIP_WITHOUT_DATABASE]

M = MAPPERS
NOTE = "Synthetic note to the lab."
CONDITION_NOTE = "Synthetic note on a problem."

#: The three tables 0035 opens (gen_db_rules.INTEGRATION_READ_TABLES): a column and which of
#: the clinic's rows it should find there.
READS = {
    "admin.lab_provider": ("id", "lab"),
    "admin.compendium_test": ("id", "test"),
    "clinical.annotation": ("service_request_id", "order"),
}


@pytest.fixture(scope="module")
def worker() -> Iterator[Engine]:
    engine = create_engine(sync_url(), poolclass=NullPool)
    switch_to_role(engine, "shri_integration")
    yield engine
    engine.dispose()


@pytest.fixture(scope="module")
def clinic(app_engine: Engine, admin_engine: Engine) -> dict[str, Any]:
    """A clinic with a lab, one of its tests, a code for it, a draft order of that test with a
    note to the performer, and a problem with a note of its own."""
    tenant = make_tenant(admin_engine)
    s = open_session(app_engine, tenant)
    try:
        ctx = b.practice(s)
        pt = b.patient(s)
        lab = M["lab_provider"](code="SIM-LAB", name="Example Reference Laboratory (synthetic)",
                                connection_type="direct-hl7")
        s.add(lab)
        s.flush()
        test = M["compendium_test"](lab_provider_id=lab.id, test_code="SIM-A1C",
                                    test_name="Hemoglobin A1c", specimen_type="Whole blood")
        s.add(test)
        s.flush()
        s.add(M["compendium_test_code"](compendium_test_id=test.id, code_system=systems.LOINC,
                                        code="4548-4", display="Hemoglobin A1c/Hemoglobin."
                                                               "total in Blood"))
        order = M["service_request"](status="draft", intent="order", priority="routine",
                                     code_system=systems.LOINC, code_code="4548-4",
                                     code_text="Hemoglobin A1c", subject_patient_id=pt.id,
                                     requester_practitioner_id=ctx["practitioner"].id,
                                     ext_compendium_test_id=test.id)
        order.note = [M["annotation"](text=NOTE)]
        s.add(order)
        s.flush()
        problem = b.condition(s, pt)
        problem.note = [M["annotation"](text=CONDITION_NOTE)]
        s.flush()
        s.commit()
        return {"tenant": tenant, "lab": lab.id, "test": test.id, "order": order.id,
                "patient": pt.id, "condition": problem.id}
    finally:
        conn = s.bind
        s.close()
        conn.close()  # type: ignore[union-attr]


def _in_clinic(conn: Any, tenant: Any) -> Any:
    conn.execute(text("SELECT set_config('app.current_tenant_id', :t, true)"), {"t": str(tenant)})
    return conn


@pytest.mark.parametrize("table", sorted(READS))
def test_the_worker_reads_the_test_the_lab_and_the_note_in_its_clinic_only(
        worker: Engine, admin_engine: Engine, clinic: dict[str, Any], table: str) -> None:
    column, row = READS[table]
    query = text(f"SELECT count(*) FROM {table} WHERE {column} = :k")  # noqa: S608
    key = {"k": clinic[row]}
    with worker.begin() as c:
        assert _in_clinic(c, clinic["tenant"]).execute(query, key).scalar_one() == 1
    with worker.begin() as c:
        assert _in_clinic(c, make_tenant(admin_engine)).execute(query, key).scalar_one() == 0


def test_the_worker_sees_the_notes_on_orders_and_no_other_note(
        worker: Engine, admin_engine: Engine, clinic: dict[str, Any]) -> None:
    """integration_order_notes_only: the condition's note is there (the owner sees it), but
    not for the worker, whatever it asks for."""
    with admin_engine.connect() as c:
        assert c.execute(text("SELECT count(*) FROM clinical.annotation WHERE condition_id = :c"),
                         {"c": clinic["condition"]}).scalar_one() == 1
    with worker.begin() as c:
        _in_clinic(c, clinic["tenant"])
        seen = c.execute(text("SELECT text, service_request_id FROM clinical.annotation")).all()
        assert [tuple(r) for r in seen] == [(NOTE, clinic["order"])]
        assert c.execute(text("SELECT count(*) FROM clinical.annotation WHERE condition_id = :c"),
                         {"c": clinic["condition"]}).scalar_one() == 0


async def test_the_lab_order_builder_reads_everything_as_the_worker(
        clinic: dict[str, Any]) -> None:
    """order_repository.lab_order_data, the LabOrder's one read at send time, as
    shri_integration in a system session (the outbox worker's)."""
    database = Database(Settings(database_url=SecretStr(TEST_DATABASE_URL or "")))
    switch_to_role(database.engine.sync_engine, "shri_integration")
    try:
        async with database.system_session(clinic["tenant"]) as s:
            found = await order_repository.lab_order_data(s, clinic["order"])
    finally:
        await database.dispose()
    assert found is not None
    assert (found.performer_code, found.performer_name, found.performer_test_code,
            found.note_to_performer) == ("SIM-LAB", "Example Reference Laboratory (synthetic)",
                                         "SIM-A1C", NOTE)


@pytest.mark.parametrize("sql", [
    "UPDATE admin.lab_provider SET name = name WHERE id = :lab",
    "DELETE FROM admin.lab_provider WHERE id = :lab",
    "INSERT INTO admin.lab_provider (id, tenant_id, code, name, connection_type) "
    "SELECT gen_random_uuid(), tenant_id, 'X', 'X', connection_type FROM admin.lab_provider "
    "WHERE id = :lab",
    "UPDATE admin.compendium_test SET test_name = test_name WHERE id = :test",
    "DELETE FROM admin.compendium_test WHERE id = :test",
    "INSERT INTO admin.compendium_test (id, tenant_id, lab_provider_id, test_code, test_name) "
    "SELECT gen_random_uuid(), tenant_id, id, 'X', 'X' FROM admin.lab_provider WHERE id = :lab",
    "UPDATE clinical.annotation SET text = text WHERE service_request_id = :order",
    "DELETE FROM clinical.annotation WHERE service_request_id = :order",
    "INSERT INTO clinical.annotation (id, tenant_id, service_request_id, text) "
    "SELECT gen_random_uuid(), tenant_id, id, 'X' FROM clinical.service_request "
    "WHERE id = :order",
    # Still nothing beyond what the LabOrder reads.
    "SELECT count(*) FROM admin.compendium_test_code",
    "SELECT count(*) FROM admin.compendium_aoe_question",
    "SELECT count(*) FROM admin.lab_account",
    "SELECT count(*) FROM clinical.condition",
    "SELECT count(*) FROM clinical.allergy_intolerance",
])
def test_the_worker_changes_none_of_it_and_reads_nothing_more(
        worker: Engine, clinic: dict[str, Any], sql: str) -> None:
    keys = {k: clinic[k] for k in ("lab", "test", "order") if f":{k}" in sql}
    with worker.connect() as c:
        _in_clinic(c, clinic["tenant"])
        with fails(c, "42501"):  # type: ignore[arg-type]  # a Connection nests the same way
            c.execute(text(sql), keys)
