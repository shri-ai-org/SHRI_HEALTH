"""The portal invitation email (D124), built by the worker at send time for the outbox message
`notification` / `portal-invitation` queued by core (core/portal_invitations.py).

- **The token is made here, at send time;** only its hash is stored, through
  `InvitationStorage.prepare_email`, which also gives the address (the chart's, unchanged since
  the invitation) and the clinic's name. A retry makes a new token, so only the last email's link
  works. An invitation that is used, revoked, expired or whose chart email changed is not sent
  (permanent `invitation-closed`).
- **The email:** the clinic's name and the link only, plain text, U.S. wording (D81: no clinical
  information). The link puts the token in the URL fragment (`#t=`), never a query string (D13).
- **Never logged:** the token, the link or the address.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core import portal_invitations as pi
from app.core.settings import get_settings
from app.integration.outbound import builds
from app.integration.worker import DeliveryError

storage: pi.InvitationStorage = pi.SqlInvitationStorage()


def invite_link(base: str, token: str) -> str:
    return f"{base.rstrip('/')}/invite#t={token}"


def compose(clinic: str, link: str) -> tuple[str, str]:
    """(subject, text): the clinic's name and the link, nothing else about the patient."""
    subject = f"Your invitation to the {clinic} patient portal"[:200]
    text = (f"{clinic} has invited you to its patient portal.\n\n"
            f"To set up your account, open this link within 7 days:\n{link}\n\n"
            "You'll confirm your date of birth, then choose a password on the sign-in page. "
            "The link works once.\n\n"
            "If you weren't expecting this email, you can ignore it.\n")
    return subject, text


@builds(pi.PARTNER, pi.MESSAGE_TYPE)
async def build_portal_invitation(db: AsyncSession, payload: dict[str, Any]) -> dict[str, Any]:
    base = get_settings().portal_invite_base_url
    if not base:
        raise DeliveryError("no-invite-url", permanent=True)
    try:
        invitation_id = UUID(str(payload["invitationId"]))
    except (KeyError, ValueError):
        raise DeliveryError("bad-payload", permanent=True) from None
    token = pi.new_token()
    found = await storage.prepare_email(db, invitation_id, pi.token_hash(token))
    if found is None:
        raise DeliveryError("invitation-closed", permanent=True)
    subject, text = compose(found.clinic_name, invite_link(base, token))
    return {"to": found.to, "subject": subject, "text": text}
