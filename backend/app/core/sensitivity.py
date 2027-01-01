"""Sensitivity labels (``meta_security``, v3 Confidentiality and ActCode sensitivity): the one
shared list.

``SENSITIVE_LABELS`` are every label but the ordinary confidentiality levels (L, M, N): the
restricted confidentiality labels (R, V), psychotherapy notes (PSY, D86), the 42 CFR Part 2
labels (SUD, ETH) and the other sensitivity labels (HIV, SEX, SOC, CEL). The AI reads no record
that carries one (``app.modules.ai.labels``); the chart reads in ``app.db`` show such a record
only to a user who may see it (``app.db.labelled_records``). ``RESTRICTED_LABELS`` on a patient
make the whole chart restricted (D37, ``app.core.access``).

Constants only: no queries, and no imports from ``app.db`` or ``app.modules``, so any layer may
import it.
"""
from __future__ import annotations

#: Every sensitive label, in ``SecurityLabel``'s order (app.db.models.enums).
SENSITIVE_LABELS: tuple[str, ...] = ("R", "V", "PSY", "SUD", "ETH", "HIV", "SEX", "SOC", "CEL")
#: On a patient: a restricted chart (restricted, very restricted; D37).
RESTRICTED_LABELS: tuple[str, ...] = ("R", "V")
#: Labels a chart read never opens, to anyone, the care team included: psychotherapy notes
#: (D86) and the 42 CFR Part 2 labels.
NEVER_OPENED: frozenset[str] = frozenset({"PSY", "SUD", "ETH"})
