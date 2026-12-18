"""Order sets and order batches (D135, #640 W2, migration 0044) against a live database, as
shri_app: an item orders exactly one thing for its kind; a batch is draft, then signed with
its signer or entered-in-error with a reason, and never changes after; it keeps its set,
patient and visit; its version moves on every change (If-Match); an order joins only a draft
batch of its own patient and visit, from an item of the batch's set, and only one batch; the
batch's orders are insert-only and nothing is deleted; no other role reads either table; and a
nurse communication's inbox item is a known kind. Every record is synthetic.
"""
from __future__ import annotations

import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from app.db.models import MAPPERS, systems
from app.db.tests import builders as b
from app.db.tests.conftest import SERVICE_ROLES, SKIP_WITHOUT_DATABASE, make_tenant, open_session
from app.db.tests.test_db_rules import fails

pytestmark = [pytest.mark.db, SKIP_WITHOUT_DATABASE]
M = MAPPERS
CHECK, RAISED, PRIVILEGE, UNIQUE = "23514", "P0001", "42501", "23505"


@pytest.fixture
def clinic(app_engine: Engine, admin_engine: Engine) -> Iterator[dict[str, Any]]:
    """A clinic with a lab test, an order set of two items, a patient at a visit, and two of
    the patient's draft orders at that visit."""
    tenant = make_tenant(admin_engine)
    s = open_session(app_engine, tenant)
    ctx = b.practice(s)
    s.execute(text("SELECT set_config('app.current_user_id', :u, false)"),
              {"u": str(ctx["user"].id)})
    lab = M["lab_provider"](code="SIM-LAB", name="Example Reference Laboratory (synthetic)",
                            connection_type="direct-hl7")
    s.add(lab)
    s.flush()
    test = M["compendium_test"](lab_provider_id=lab.id, test_code="SIM-BMP",
                                test_name="Basic metabolic panel", specimen_type="Serum")
    s.add(test)
    s.flush()
    order_set = M["order_set"](code="pre-procedure", name="Pre-procedure (synthetic)",
                               specialty="radiology")
    s.add(order_set)
    s.flush()
    lab_item = M["order_set_item"](order_set_id=order_set.id, sequence=1,
                                   compendium_test_id=test.id, display="Basic metabolic panel")
    nurse_item = M["order_set_item"](order_set_id=order_set.id, sequence=2,
                                     kind="nurse-communication", display="Nothing by mouth",
                                     instruction="Nothing by mouth after midnight.")
    s.add_all([lab_item, nurse_item])
    pt = b.patient(s)
    enc = b.encounter(s, pt, ctx)
    orders = [_order(s, pt, enc, ctx, test.id) for _ in range(2)]
    s.commit()
    yield {"s": s, "tenant": tenant, "ctx": ctx, "user": ctx["user"].id, "set": order_set.id,
           "lab_item": lab_item.id, "nurse_item": nurse_item.id, "patient": pt, "visit": enc,
           "orders": orders, "test": test.id}
    conn = s.bind
    s.close()
    conn.close()  # type: ignore[union-attr]


def _order(s: Session, pt: Any, enc: Any, ctx: dict[str, Any], test: uuid.UUID) -> uuid.UUID:
    order = M["service_request"](status="draft", intent="order", priority="routine",
                                 code_system=systems.LOINC, code_code="24321-2",
                                 code_text="Basic metabolic panel", subject_patient_id=pt.id,
                                 encounter_id=enc.id,
                                 requester_practitioner_id=ctx["practitioner"].id,
                                 ext_compendium_test_id=test)
    s.add(order)
    s.flush()
    return order.id  # type: ignore[no-any-return]


def _batch(c: dict[str, Any], **kw: Any) -> uuid.UUID:
    s = c["s"]
    batch = M["order_batch"](order_set_id=c["set"], patient_id=c["patient"].id,
                             encounter_id=c["visit"].id, **kw)
    s.add(batch)
    s.flush()
    return batch.id  # type: ignore[no-any-return]


def _join(s: Session, batch: uuid.UUID, order: uuid.UUID, item: uuid.UUID) -> None:
    s.execute(text("INSERT INTO admin.order_batch_order (id, tenant_id, order_batch_id, "
                   "service_request_id, order_set_item_id) SELECT gen_random_uuid(), "
                   "tenant_id, :b, :o, :i FROM admin.order_batch WHERE id = :b"),
              {"b": batch, "o": order, "i": item})


def _item(s: Session, c: dict[str, Any], sequence: int, **kw: Any) -> None:
    s.execute(text("INSERT INTO admin.order_set_item (id, tenant_id, order_set_id, sequence, "
                   f"{', '.join(kw)}) VALUES (gen_random_uuid(), :t, :set, :n, "  # noqa: S608
                   f"{', '.join(':' + k for k in kw)})"),
              {"t": c["tenant"], "set": c["set"], "n": sequence, **kw})


# ====================================================================== items
def test_an_item_orders_exactly_one_thing_for_its_kind(clinic: dict[str, Any]) -> None:
    s, test = clinic["s"], clinic["test"]
    _item(s, clinic, 3, kind="referral", referral_specialty="2084N0400X", display="Neurology")
    _item(s, clinic, 4, kind="imaging", code_system=systems.LOINC, code="36643-5",
          display="Chest X-ray")                                  # a coded order, as before
    refused = [
        {"kind": "referral", "display": "No specialty"},
        {"kind": "referral", "referral_specialty": "2084N0400X", "compendium_test_id": test},
        {"kind": "nurse-communication", "display": "No instruction"},
        {"kind": "nurse-communication", "instruction": "Weigh daily.",
         "referral_specialty": "2084N0400X"},
        {"kind": "laboratory", "display": "Nothing to order"},
        {"kind": "laboratory", "compendium_test_id": test, "instruction": "Fast first."},
    ]
    for n, kw in enumerate(refused, start=5):
        with fails(s, CHECK, "ck_order_set_item_one_orderable"):
            _item(s, clinic, n, **kw)
    with fails(s, CHECK, "ck_order_set_item_instruction_given"):
        _item(s, clinic, 20, kind="nurse-communication", instruction="   ")
    with fails(s, CHECK, "ck_order_set_item_kind_codes"):
        _item(s, clinic, 21, kind="medication", compendium_test_id=test)   # never (D97, D110)
    with fails(s, CHECK, "ck_order_set_item_default_priority_codes"):
        _item(s, clinic, 22, compendium_test_id=test, default_priority="whenever")
    row = s.execute(text("SELECT kind, default_priority, selected_by_default FROM "
                         "admin.order_set_item WHERE id = :i"), {"i": clinic["lab_item"]}).one()
    assert tuple(row) == ("laboratory", "routine", True)


# ====================================================================== batches
def test_a_batch_is_signed_once_with_its_signer_and_then_never_changes(
        clinic: dict[str, Any]) -> None:
    s, user = clinic["s"], clinic["user"]
    batch = _batch(clinic)
    _join(s, batch, clinic["orders"][0], clinic["lab_item"])

    def version() -> int:
        return int(s.execute(text("SELECT version FROM admin.order_batch WHERE id = :b"),
                             {"b": batch}).scalar_one())

    assert version() == 1
    with fails(s, CHECK, "ck_order_batch_signed_has_signer"):
        s.execute(text("UPDATE admin.order_batch SET status = 'signed' WHERE id = :b"),
                  {"b": batch})
    s.execute(text("UPDATE admin.order_batch SET status = 'signed', signed_at = now(), "
                   "signed_by_user_id = :u WHERE id = :b"), {"b": batch, "u": user})
    assert version() == 2                                  # the ETag moves (A41)
    for change in ("status = 'entered-in-error', status_reason = 'Wrong patient'",
                   "status_reason = 'Late note'"):
        with fails(s, RAISED, "order_batch_final"):
            s.execute(text(f"UPDATE admin.order_batch SET {change} WHERE id = :b"),  # noqa: S608
                      {"b": batch})
    with fails(s, RAISED, "order_batch_not_draft"):        # a signed batch takes no more orders
        _join(s, batch, clinic["orders"][1], clinic["lab_item"])


def test_a_withdrawn_batch_needs_its_reason_and_keeps_what_it_was_for(
        clinic: dict[str, Any], app_engine: Engine) -> None:
    s, ctx = clinic["s"], clinic["ctx"]
    batch = _batch(clinic)
    other_visit = b.encounter(s, clinic["patient"], ctx)
    other_patient = b.patient(s, "Okafor", "Grace")
    # shri_app may not even name them (the column grant); the trigger stops anyone else.
    for column, value in (("encounter_id", other_visit.id), ("patient_id", other_patient.id),
                          ("created_at", "2026-01-01")):
        with fails(s, PRIVILEGE):
            s.execute(text(f"UPDATE admin.order_batch SET {column} = :v "  # noqa: S608
                           "WHERE id = :b"), {"b": batch, "v": value})
    for reason in (None, "  "):
        with fails(s, CHECK, "ck_order_batch_entered_in_error_has_reason"):
            s.execute(text("UPDATE admin.order_batch SET status = 'entered-in-error', "
                           "status_reason = :r WHERE id = :b"), {"b": batch, "r": reason})
    s.execute(text("UPDATE admin.order_batch SET status = 'entered-in-error', "
                   "status_reason = 'Applied to the wrong visit' WHERE id = :b"), {"b": batch})
    with fails(s, RAISED, "order_batch_final"):
        s.execute(text("UPDATE admin.order_batch SET status = 'draft', status_reason = NULL "
                       "WHERE id = :b"), {"b": batch})
    # A visit of another patient can't be named at all (the same-patient key).
    with fails(s, "23503"):
        M_batch = M["order_batch"](order_set_id=clinic["set"], patient_id=other_patient.id,
                                   encounter_id=clinic["visit"].id)
        s.add(M_batch)
        s.flush()


def test_an_order_joins_one_draft_batch_of_its_own_visit_and_set(
        clinic: dict[str, Any]) -> None:
    s, ctx = clinic["s"], clinic["ctx"]
    batch = _batch(clinic)
    first, second = clinic["orders"]
    _join(s, batch, first, clinic["lab_item"])
    with fails(s, UNIQUE, "uq_order_batch_order_service_request_id"):
        _join(s, _batch(clinic), first, clinic["lab_item"])     # never in two batches

    other_visit = b.encounter(s, clinic["patient"], ctx)
    elsewhere = _order(s, clinic["patient"], other_visit, ctx, clinic["test"])
    other_patient = b.patient(s, "Okafor", "Grace")
    theirs = _order(s, other_patient, b.encounter(s, other_patient, ctx), ctx, clinic["test"])
    for order in (elsewhere, theirs):
        with fails(s, RAISED, "order_batch_same_visit"):
            _join(s, batch, order, clinic["lab_item"])

    other_set = M["order_set"](code="post-procedure", name="Post-procedure (synthetic)")
    s.add(other_set)
    s.flush()
    foreign = M["order_set_item"](order_set_id=other_set.id, sequence=1,
                                  compendium_test_id=clinic["test"], display="BMP")
    s.add(foreign)
    s.flush()
    with fails(s, RAISED, "order_batch_same_set"):
        _join(s, batch, second, foreign.id)
    _join(s, batch, second, clinic["nurse_item"])
    assert s.execute(text("SELECT count(*) FROM admin.order_batch_order WHERE "
                          "order_batch_id = :b"), {"b": batch}).scalar_one() == 2


# ====================================================================== privileges
def test_nothing_is_deleted_and_the_orders_of_a_batch_never_change(
        clinic: dict[str, Any]) -> None:
    s = clinic["s"]
    batch = _batch(clinic)
    _join(s, batch, clinic["orders"][0], clinic["lab_item"])
    s.commit()
    with fails(s, PRIVILEGE):
        s.execute(text("DELETE FROM admin.order_batch WHERE id = :b"), {"b": batch})
    with fails(s, PRIVILEGE):
        s.execute(text("DELETE FROM admin.order_batch_order WHERE order_batch_id = :b"),
                  {"b": batch})
    with fails(s, PRIVILEGE):
        s.execute(text("UPDATE admin.order_batch_order SET order_set_item_id = :i "
                       "WHERE order_batch_id = :b"), {"b": batch, "i": clinic["nurse_item"]})
    with fails(s, PRIVILEGE):                       # only the status, signer and reason change
        s.execute(text("UPDATE admin.order_batch SET version = 7 WHERE id = :b"), {"b": batch})


def test_no_other_role_reads_a_batch(admin_engine: Engine) -> None:
    with admin_engine.connect() as c:
        for role in SERVICE_ROLES:
            for table in ("admin.order_batch", "admin.order_batch_order"):
                for priv in ("SELECT", "INSERT", "UPDATE", "DELETE"):
                    granted = c.execute(text("SELECT has_table_privilege(:r, :t, :p)"),
                                        {"r": role, "t": table, "p": priv}).scalar_one()
                    expected = role == "shri_app" and (
                        priv in ("SELECT", "INSERT")
                        or (priv == "UPDATE" and table == "admin.order_batch"))
                    assert granted is False or expected, (role, table, priv)
                    if role == "shri_app" and priv != "UPDATE":
                        assert granted is expected, (role, table, priv)


def test_another_clinic_sees_no_batch(clinic: dict[str, Any], app_engine: Engine,
                                      admin_engine: Engine) -> None:
    _batch(clinic)
    clinic["s"].commit()
    other = open_session(app_engine, make_tenant(admin_engine))
    try:
        assert other.execute(text("SELECT count(*) FROM admin.order_batch")).scalar_one() == 0
    finally:
        conn = other.bind
        other.close()
        conn.close()  # type: ignore[union-attr]


# ====================================================================== the inbox (W3)
def test_a_nurse_communication_is_an_inbox_kind(clinic: dict[str, Any]) -> None:
    s = clinic["s"]
    s.add(M["work_item"](item_type="nurse-communication", title="Nothing by mouth after midnight",
                         priority=1, patient_id=clinic["patient"].id,
                         service_request_id=clinic["orders"][0]))
    s.flush()       # 0044's item-type CHECK takes it (an unknown kind is refused by the same
    #                 CHECK, which test_db_rules compares with the model's enum)
