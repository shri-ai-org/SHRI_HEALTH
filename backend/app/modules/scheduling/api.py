"""Scheduling and check-in API (batch 1, contracts/openapi/modules/scheduling.yaml). Routes are
added PR by PR, following contracts/docs/IMPL_BATCH1_PLAN.md; each route's operation_id is the
contract's operationId.

PR-3/PR-4 (demo step 2): the booking lists, free times, book, reschedule, cancel, the appointment
list and one appointment, and the status board.
PR-5 (demo step 3): check-in and its undo. Rooming (demo step 7): the visit steps
(recordVisitStatus). Check-out (demo step 11, D98): checkOutAppointment, and the visit's follow-up
request on the appointment and the staff status board.

**Waiting for core (T50):** ``appointments:check-out`` is not in core's permission catalogue yet
and ``require()`` refuses an unknown name at import, so ``checkOutAppointment`` is mounted by
``mount_pending_routes`` only once core knows it (the tests mount it with T50's grant). Nothing
stands in for the missing permission.

The permission (`require`) is the first
dependency. A `facilityId` the user isn't assigned to is 404 (core's facility filter): in the
query core checks it, in a body or a stored appointment the service does. Operations whose x-audit
takes the patient from the result or the body hand those patients to core's audit hook.
"""

from datetime import UTC, date, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Path, Query, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import audit_patients
from app.core.deps import CurrentUser, require, tenant_db
from app.core.permissions import is_known_permission

from . import schemas, service
from .reference import PracticeSetupReads, reference

router = APIRouter(tags=["scheduling"])

APPOINTMENT = "/appointments/{appointmentId}"

DB = Annotated[AsyncSession, Depends(tenant_db)]
Ref = Annotated[PracticeSetupReads, Depends(reference)]
AppointmentId = Annotated[UUID, Path(alias="appointmentId")]
Limit = Annotated[int, Query(ge=1, le=100)]
Cursor = Annotated[str | None, Query(max_length=512, pattern=r"^[A-Za-z0-9_-]+$")]
FacilityQuery = Annotated[UUID | None, Query(alias="facilityId")]
ProviderQuery = Annotated[UUID | None, Query(alias="providerId")]


def _now() -> datetime:
    return datetime.now(UTC)


#: The contract's ``x-facility-scope: clinic`` (D138 (1a)): a user who may book names any facility
#: of the clinic in these operations. The service applies it (service.booking_facility); core's
#: ``facilityId`` query check can read it from the matched route.
CLINIC_SCOPE: dict[str, Any] = {"x-facility-scope": "clinic"}


# ---------------------------------------------------------------- booking reference lists (D49)
@router.get("/booking/facilities", operation_id="listBookableFacilities",
            response_model=schemas.BookableFacilityList, response_model_exclude_none=True,
            openapi_extra=CLINIC_SCOPE)
async def list_bookable_facilities(
    user: Annotated[CurrentUser, Depends(require("scheduling-reference:read"))],
    db: DB, ref: Ref, limit: Limit = 50, cursor: Cursor = None,
) -> schemas.BookableFacilityList:
    items, next_cursor = service.page(await service.bookable_facilities(db, ref, user), limit,
                                      service.decode_cursor(cursor))
    return schemas.BookableFacilityList(items=items, next_cursor=next_cursor)


@router.get("/booking/locations", operation_id="listBookableLocations",
            response_model=schemas.BookableLocationList, response_model_exclude_none=True,
            openapi_extra=CLINIC_SCOPE)
async def list_bookable_locations(
    user: Annotated[CurrentUser, Depends(require("scheduling-reference:read"))],
    db: DB, ref: Ref, facility_id: FacilityQuery = None, limit: Limit = 50,
    cursor: Cursor = None,
) -> schemas.BookableLocationList:
    items, next_cursor = service.page(
        await service.bookable_locations(db, ref, user, facility_id), limit,
        service.decode_cursor(cursor))
    return schemas.BookableLocationList(items=items, next_cursor=next_cursor)


@router.get("/booking/providers", operation_id="listBookableProviders",
            response_model=schemas.BookableProviderList, response_model_exclude_none=True,
            openapi_extra=CLINIC_SCOPE)
async def list_bookable_providers(
    user: Annotated[CurrentUser, Depends(require("scheduling-reference:read"))],
    db: DB, ref: Ref, facility_id: FacilityQuery = None, limit: Limit = 50,
    cursor: Cursor = None,
) -> schemas.BookableProviderList:
    items, next_cursor = service.page(
        await service.bookable_providers(db, ref, user, facility_id), limit,
        service.decode_cursor(cursor))
    return schemas.BookableProviderList(items=items, next_cursor=next_cursor)


@router.get("/booking/appointment-types", operation_id="listBookableAppointmentTypes",
            response_model=schemas.BookableAppointmentTypeList,
            response_model_exclude_none=True)
async def list_bookable_appointment_types(
    user: Annotated[CurrentUser, Depends(require("scheduling-reference:read"))],
    db: DB, ref: Ref, limit: Limit = 50, cursor: Cursor = None,
) -> schemas.BookableAppointmentTypeList:
    items, next_cursor = service.page(await service.bookable_types(db, ref), limit,
                                      service.decode_cursor(cursor))
    return schemas.BookableAppointmentTypeList(items=items, next_cursor=next_cursor)


# ----------------------------------------------------------------------------------- free times
@router.get("/slots", operation_id="listSlots", response_model=schemas.SlotList,
            response_model_exclude_none=True, openapi_extra=CLINIC_SCOPE)
async def list_slots(
    user: Annotated[CurrentUser, Depends(require("slots:read"))],
    db: DB, ref: Ref, day: Annotated[date, Query(alias="date")],
    facility_id: Annotated[UUID, Query(alias="facilityId")],
    provider_id: ProviderQuery = None,
    appointment_type_id: Annotated[UUID | None, Query(alias="appointmentTypeId")] = None,
    limit: Limit = 50, cursor: Cursor = None,
) -> schemas.SlotList:
    fac, free = await service.free_times(db, ref, user, facility_id, day, provider_id,
                                         appointment_type_id, _now())
    items, next_cursor = service.page(free, limit, service.decode_cursor(cursor))
    return schemas.SlotList(items=items, next_cursor=next_cursor, time_zone=fac.time_zone)


# --------------------------------------------------------------------------------- appointments
@router.get("/appointments", operation_id="listAppointments",
            response_model=schemas.AppointmentList, response_model_exclude_none=True)
async def list_appointments(
    user: Annotated[CurrentUser, Depends(require("appointments:read"))],
    request: Request, db: DB, ref: Ref,
    day: Annotated[date | None, Query(alias="date")] = None,
    date_from: Annotated[date | None, Query(alias="dateFrom")] = None,
    date_to: Annotated[date | None, Query(alias="dateTo")] = None,
    facility_id: FacilityQuery = None, provider_id: ProviderQuery = None,
    patient_id: Annotated[UUID | None, Query(alias="patientId")] = None,
    statuses: Annotated[list[schemas.AppointmentStatus] | None,
                        Query(alias="status", max_length=6)] = None,
    limit: Limit = 50, cursor: Cursor = None,
) -> schemas.AppointmentList:
    days = service.date_range(day, date_from, date_to, patient_id)
    items, next_cursor, zone = await service.list_view(
        db, ref, user, days=days, facility_id=facility_id, provider_id=provider_id,
        patient_id=patient_id, statuses=statuses, limit=limit,
        offset=service.decode_cursor(cursor))
    audit_patients(request, [a.patient.id for a in items])  # x-audit patient "result"
    return schemas.AppointmentList(items=items, next_cursor=next_cursor, time_zone=zone)


@router.get("/patients/{patientId}/appointments", operation_id="listPatientAppointments",
            response_model=schemas.AppointmentList, response_model_exclude_none=True)
async def list_patient_appointments(
    user: Annotated[CurrentUser, Depends(require("appointments:read"))],
    patient_id: Annotated[UUID, Path(alias="patientId")], db: DB, ref: Ref,
    date_from: Annotated[date | None, Query(alias="dateFrom")] = None,
    date_to: Annotated[date | None, Query(alias="dateTo")] = None,
    limit: Limit = 50, cursor: Cursor = None,
) -> schemas.AppointmentList:
    """x-audit patient "patientId": core names the path's patient."""
    items, next_cursor, zone = await service.patient_history(
        db, ref, user, patient_id, date_from=date_from, date_to=date_to, limit=limit,
        offset=service.decode_cursor(cursor))
    return schemas.AppointmentList(items=items, next_cursor=next_cursor, time_zone=zone)


@router.post("/appointments", operation_id="bookAppointment",
             status_code=status.HTTP_201_CREATED, response_model=schemas.Appointment,
             response_model_exclude_none=True, openapi_extra=CLINIC_SCOPE)
async def book_appointment(
    user: Annotated[CurrentUser, Depends(require("appointments:create"))],
    body: schemas.AppointmentCreate, request: Request, response: Response, db: DB, ref: Ref,
) -> schemas.Appointment:
    appointment_id = await service.book(db, ref, user, body, _now())
    audit_patients(request, [body.patient_id])  # x-audit patient "body:/patientId"
    await db.commit()
    created, version = await service.booked(db, user, appointment_id)
    response.headers["ETag"] = service.etag(version)
    response.headers["Location"] = f"/api/v1/appointments/{appointment_id}"
    return created


@router.get(APPOINTMENT, operation_id="getAppointment", response_model=schemas.Appointment,
            response_model_exclude_none=True)
async def get_appointment(
    user: Annotated[CurrentUser, Depends(require("appointments:read"))],
    appointment_id: AppointmentId, request: Request, response: Response, db: DB,
) -> schemas.Appointment:
    found, version = await service.one(db, user, appointment_id)
    audit_patients(request, [found.patient.id])  # x-audit patient "result"
    response.headers["ETag"] = service.etag(version)
    return found


@router.patch(APPOINTMENT, operation_id="updateAppointment", response_model=schemas.Appointment,
              response_model_exclude_none=True)
async def update_appointment(
    user: Annotated[CurrentUser, Depends(require("appointments:update"))],
    appointment_id: AppointmentId, body: schemas.AppointmentPatch, request: Request,
    response: Response, db: DB, ref: Ref,
    if_match: Annotated[str | None, Header(alias="If-Match", max_length=128)] = None,
) -> schemas.Appointment:
    await service.edit(db, ref, user, appointment_id, body, if_match)
    edited, version = await service.one(db, user, appointment_id)
    audit_patients(request, [edited.patient.id])  # x-audit patient "result"
    await db.commit()
    response.headers["ETag"] = service.etag(version)
    return edited


@router.post(APPOINTMENT + "/reschedule", operation_id="rescheduleAppointment",
             status_code=status.HTTP_201_CREATED, response_model=schemas.Appointment,
             response_model_exclude_none=True, openapi_extra=CLINIC_SCOPE)
async def reschedule_appointment(
    user: Annotated[CurrentUser, Depends(require("appointments:reschedule"))],
    appointment_id: AppointmentId, body: schemas.RescheduleRequest, request: Request,
    response: Response, db: DB, ref: Ref,
) -> schemas.Appointment:
    new_id = await service.reschedule(db, ref, user, appointment_id, body, _now())
    created, version = await service.booked(db, user, new_id)
    audit_patients(request, [created.patient.id])  # x-audit patient "result"
    await db.commit()
    response.headers["ETag"] = service.etag(version)
    response.headers["Location"] = f"/api/v1/appointments/{new_id}"
    return created


@router.post(APPOINTMENT + "/cancel", operation_id="cancelAppointment",
             response_model=schemas.Appointment, response_model_exclude_none=True)
async def cancel_appointment(
    user: Annotated[CurrentUser, Depends(require("appointments:cancel"))],
    appointment_id: AppointmentId, body: schemas.CancelRequest, request: Request,
    response: Response, db: DB,
) -> schemas.Appointment:
    await service.cancel(db, user, appointment_id, body)
    cancelled, version = await service.one(db, user, appointment_id)
    audit_patients(request, [cancelled.patient.id])  # x-audit patient "result"
    await db.commit()
    response.headers["ETag"] = service.etag(version)
    return cancelled


# ----------------------------------------------------------------------- check-in and its undo
@router.post(APPOINTMENT + "/check-in", operation_id="checkInAppointment",
             response_model=schemas.CheckInResult, response_model_exclude_none=True)
async def check_in_appointment(
    user: Annotated[CurrentUser, Depends(require("appointments:check-in"))],
    appointment_id: AppointmentId, body: schemas.CheckInRequest, request: Request,
    response: Response, db: DB,
) -> schemas.CheckInResult:
    """The Idempotency-Key is required (x-idempotency: required): core claims and replays it."""
    encounter_id, check_id = await service.check_in(db, user, appointment_id, body.self_pay,
                                                    _now())
    found, version = await service.one(db, user, appointment_id)
    audit_patients(request, [found.patient.id])  # x-audit patient "result"
    await db.commit()
    response.headers["ETag"] = service.etag(version)
    return schemas.CheckInResult(appointment=found, encounter_id=encounter_id,
                                 eligibility_check_id=check_id)


@router.post(APPOINTMENT + "/undo-check-in", operation_id="undoCheckIn",
             response_model=schemas.Appointment, response_model_exclude_none=True)
async def undo_check_in(
    user: Annotated[CurrentUser, Depends(require("appointments:undo-check-in"))],
    appointment_id: AppointmentId, body: schemas.UndoCheckInRequest, request: Request, db: DB,
) -> schemas.Appointment:
    await service.undo_check_in(db, user, appointment_id, body.reason)
    found, _ = await service.one(db, user, appointment_id)
    audit_patients(request, [found.patient.id])  # x-audit patient "result"
    await db.commit()
    return found


# ---------------------------------------------------------------------------------- visit steps
@router.post(APPOINTMENT + "/status", operation_id="recordVisitStatus",
             response_model=schemas.Appointment, response_model_exclude_none=True)
async def record_visit_status(
    user: Annotated[CurrentUser, Depends(require("appointments:status"))],
    appointment_id: AppointmentId, body: schemas.StatusChangeRequest, request: Request,
    response: Response, db: DB, ref: Ref,
) -> schemas.Appointment:
    """Arrived, roomed (the encounter is triaged and in the room), with provider or no-show;
    the status board shows the step (D60). Check-out is its own action (D98)."""
    await service.record_status(db, ref, user, appointment_id, body, _now())
    found, version = await service.one(db, user, appointment_id)
    audit_patients(request, [found.patient.id])  # x-audit patient "result"
    await db.commit()
    response.headers["ETag"] = service.etag(version)
    return found


# --------------------------------------------------------------------------------- status board
@router.get("/status-board", operation_id="getStatusBoard",
            response_model=schemas.StatusBoardList, response_model_exclude_none=True)
async def get_status_board(
    user: Annotated[CurrentUser, Depends(require("status-board:read"))],
    request: Request, db: DB, ref: Ref,
    facility_id: Annotated[UUID, Query(alias="facilityId")],
    day: Annotated[date | None, Query(alias="date")] = None,
    provider_id: ProviderQuery = None,
    view: Literal["shared", "staff"] = "shared",
    limit: Limit = 100, cursor: Cursor = None,
) -> schemas.StatusBoardList:
    found, named = await service.board(db, ref, user, facility_id, day, provider_id, view,
                                       limit, service.decode_cursor(cursor), _now())
    audit_patients(request, named)  # x-audit patient "result": the patients shown by name
    return found


# ------------------------------------------------- routes waiting for core's permissions (T50)
#: The permission each waiting route needs (NOTE_FOR_THULASI T50; SECURITY_MODEL §4.2).
PENDING_PERMISSIONS = {"checkOutAppointment": "appointments:check-out"}


def mount_pending_routes(target: APIRouter, exclude: frozenset[str] = frozenset()
                         ) -> frozenset[str]:
    """Adds each waiting route whose permission core now knows (except those in ``exclude``,
    already mounted); returns their operationIds. ``require()`` is called only here, after that
    check, so an unknown name never reaches it."""
    if "checkOutAppointment" in exclude or not is_known_permission(
            PENDING_PERMISSIONS["checkOutAppointment"]):
        return frozenset()

    @target.post(APPOINTMENT + "/check-out", operation_id="checkOutAppointment",
                 response_model=schemas.Appointment, response_model_exclude_none=True)
    async def check_out_appointment(
        user: Annotated[CurrentUser, Depends(require("appointments:check-out"))],
        appointment_id: AppointmentId, request: Request, db: DB,
    ) -> schemas.Appointment:
        """Ends the visit flow at the desk (D98). Idempotency-Key is optional (x-idempotency:
        supported): core claims and replays it."""
        await service.check_out(db, user, appointment_id)
        found, _ = await service.one(db, user, appointment_id)
        audit_patients(request, [found.patient.id])  # x-audit patient "result"
        await db.commit()
        return found

    return frozenset({"checkOutAppointment"})


#: The waiting routes this process serves: none until core has T50's permission.
MOUNTED_PENDING = mount_pending_routes(router)

# ------------------------------------------------------- patient portal: own appointments (B8a)
from .portal_api import router as _portal_router  # noqa: E402 (after this module's routes)

router.include_router(_portal_router)
