"""A practitioner added while its appointment moves can't be double-booked (#471's gap).

  public.shri_participant_sync()
      The BEFORE INSERT OR UPDATE trigger on clinical.appointment_participant copies the
      appointment's period and whether it blocks (ext_blocking) onto the row, for
      ex_appointment_participant_no_double_booking. It read the appointment without locking it,
      so a practitioner row inserted while another transaction moved or reinstated the
      appointment copied the old period or status, and nothing recomputed it after that
      transaction committed: the practitioner could be booked twice for one slot. It now reads
      the appointment FOR NO KEY UPDATE OF ap, so it waits for that transaction and copies what
      it committed. FOR NO KEY UPDATE is the lock an UPDATE of the appointment takes, and the
      one the insert's own touch of its appointment (trg_appointment_participant_touch) took
      anyway, only later: it doesn't conflict with the KEY SHARE locks of foreign-key checks,
      and when the trigger runs from trg_appointment_sync the transaction already holds it.
      Nothing else in the function changes; 0051's pinned definition comes back on downgrade.

On #463's pinned definition (0051): the function keeps its qualified tables and its
search_path pinned to pg_catalog, pg_temp, and the downgrade restores that definition (Thulasi's
#482 review). Renumbered from 0033, re-parented onto #463's 0046, then 0049, now 0051 (after
#747's 0050); the number follows merge order.

Revision ID: 0052
Revises: 0051
Create Date: 2026-11-20
"""
from __future__ import annotations

from alembic import op

revision = "0052"
down_revision = "0051"
branch_labels = None
depends_on = None

# 0051's pinned function (#463, sql_0051/01_qualify_and_pin.sql), with the appointment's lock
# or without it.
_PARTICIPANT_SYNC = """
CREATE OR REPLACE FUNCTION public.shri_participant_sync()
 RETURNS trigger
 LANGUAGE plpgsql
 SET search_path = pg_catalog, pg_temp
AS $function$
DECLARE a record;
BEGIN
  SELECT ap.start, ap."end", ap.status, ap.ext_overbook, coalesce(t.allow_overlap, false) AS ok
    INTO a FROM clinical.appointment ap
    LEFT JOIN admin.appointment_type t ON t.id = ap.ext_appointment_type_id
   WHERE ap.id = NEW.appointment_id@LOCK@;
  NEW.period_start := a.start;
  NEW.period_end := a."end";
  NEW.ext_blocking := NEW.actor_practitioner_id IS NOT NULL AND a.start IS NOT NULL
                      AND a.status IN ('booked', 'arrived', 'checked-in', 'pending')
                      AND NOT a.ext_overbook AND NOT a.ok AND NEW.status <> 'declined';
  RETURN NEW;
END $function$;
"""


def _participant_sync(lock: str) -> str:
    return _PARTICIPANT_SYNC.replace("@LOCK@", lock)


def upgrade() -> None:
    op.execute(_participant_sync(" FOR NO KEY UPDATE OF ap"))


def downgrade() -> None:
    op.execute(_participant_sync(""))
