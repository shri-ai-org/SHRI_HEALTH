"""The accession number on every seeded report, and the radiologist who signed each imaging
report (Vimal on #85, 2 Jan: #959 shows both, and none of the seeded reports had either).

Invented, like everything the seed writes (D12, D112):

- **The accession number** (``accession``): ``LAB`` or ``RAD``, the collection or study day in
  the clinic's zone (``yymmdd``), and six digits from a SHA-256 of the report's fixed ID, for
  example ``RAD260922-048213``. So a reset writes the same number again, and no two seeded
  reports share one (a test checks). 16 characters, within the contract's 60 (``record_report``).
- **The radiologist** (``radiologist``, imaging reports only): one of ``RADIOLOGISTS``, picked by
  the same digest. Realistic invented names, letters only, none sharing a first or last name
  with anyone else the seed names (a test checks), none a team member's or a famous person's.

``SeedFhirStore`` is the seed's FHIR store: its ``record_report`` fills both on a report that
carries neither, so every seed layer that writes a report gets them without repeating it.
"""
from __future__ import annotations

import hashlib
from dataclasses import replace

from sqlalchemy.ext.asyncio import AsyncSession

from app.db import fhir_store as fs
from app.db.seed.demo import CLINIC_ZONE

#: The radiologists who sign the seeded imaging reports, as the report gives the signer.
RADIOLOGISTS = ("Celeste Marwood, MD", "Tobias Okonjo, MD", "Ingrid Solvang, MD",
                "Rafael Quintero, MD")


def _digest(report: fs.ReportIn) -> int:
    if report.id is None:
        raise ValueError("a seeded report has its fixed ID")
    return int.from_bytes(hashlib.sha256(f"shri-seed-report:{report.id}".encode()).digest()[:8])


def accession(report: fs.ReportIn) -> str:
    """The report's invented accession number (the module docstring)."""
    day = report.effective.astimezone(CLINIC_ZONE)
    return f"{'RAD' if report.category == 'RAD' else 'LAB'}{day:%y%m%d}-" \
           f"{_digest(report) % 1_000_000:06d}"


def radiologist(report: fs.ReportIn) -> str | None:
    """Who signed an imaging report; None for a lab report."""
    if report.category != "RAD":
        return None
    return RADIOLOGISTS[_digest(report) // 1_000_000 % len(RADIOLOGISTS)]


def labelled(report: fs.ReportIn) -> fs.ReportIn:
    """The report with its accession number and, for imaging, its radiologist, unless it
    already names them."""
    return replace(report, accession_number=report.accession_number or accession(report),
                   interpreter_name=report.interpreter_name or radiologist(report))


class SeedFhirStore(fs.SqlFhirStore):
    """The FHIR store as the seed uses it: every report it records is ``labelled``."""

    async def record_report(self, db: AsyncSession, data: fs.ReportIn) -> fs.Written:
        return await super().record_report(db, labelled(data))
