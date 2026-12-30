"""One test email through the real Brevo sender, for a demo host's first check (no outbox, no
database, no patient data):

    python -m app.integration.email_selftest --to <an address on EMAIL_TEAM_ALLOWLIST>

Run it in the integration-worker container, which has what the sender needs: its OpenBao token
(BREVO_API_KEY), the allowlist, the sender address and the egress route to api.brevo.com.

- **Refuses** any address that isn't on the allowlist, and runs only when Brevo is configured:
  it never sends to Mailpit or anywhere else, so a pass means Brevo accepted the mail.
- **Prints one line:** `sent <Brevo's message ID>`, or `refused <reason>` / `failed <code>`
  (the sender's codes: `http-401` for a bad key, `http-429` for the daily limit, `timeout`,
  `connection-failed` ...). Never the key, the address or Brevo's reply body.
- **Exit codes:** 0 sent, 1 failed, 2 refused.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from collections.abc import Sequence
from uuid import uuid4

import httpx

from app.core.config import Settings
from app.core.settings import get_settings
from app.integration.mail import EmailSender, parse
from app.integration.worker import DeliveryError

SUBJECT = "Shri-AI Health email test"
TEXT = ("This is a test email from Shri-AI Health's demo server, sent by the email self-test. "
        "It contains no patient information. No reply is needed.")


async def run(settings: Settings, to: str, *, client: httpx.AsyncClient | None = None
              ) -> tuple[int, str]:
    """(exit code, the one line to print)."""
    address = to.strip()
    if address.lower() not in settings.team_addresses():
        return 2, "refused not-on-allowlist"
    if settings.brevo_api_key is None:
        return 2, "refused no-brevo-key"
    try:
        email = parse({"to": address, "subject": SUBJECT, "text": TEXT})
    except DeliveryError as error:
        return 2, f"refused {error.code}"
    sender = EmailSender(settings, client=client)
    try:
        found = await sender.brevo(email, uuid4())
    except DeliveryError as error:
        return 1, f"failed {error.code}"
    finally:
        await sender.aclose()
    return 0, f"sent {found}"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.integration.email_selftest",
                                     description="Send one test email through Brevo.")
    parser.add_argument("--to", required=True, help="an address on EMAIL_TEAM_ALLOWLIST")
    args = parser.parse_args(argv)
    code, line = asyncio.run(run(get_settings(), args.to))
    print(line)
    return code


if __name__ == "__main__":
    sys.exit(main())
