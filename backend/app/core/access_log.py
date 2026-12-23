"""uvicorn's access log names paths only, never query strings (T53, D105, D13).

Some query strings are credentials: a download link's token (`/files/{fileId}/content?token=…`
and the portal's `/portal/me/files/{fileId}/content?token=…`)
and the sign-in callbacks' Keycloak `code` and `state` (`/auth/callback`,
`/portal/auth/callback`). Others may carry search terms. So every logged path shows `?…` in
place of its query, as nginx logs `$uri` only (infra/nginx/nginx.conf,
infra/deploy/nginx/shri.conf.template). Core's own log lines name only the path, never the query.

The DICOMweb proxy's paths (D132) carry study, series and instance UIDs after `/dicomweb/`,
which can encode dates (D13): every logged path, here, in core's own log lines
(`loggable_path`) and in nginx, ends at `/dicomweb/…`.

The public pre-registration form's path carries the practice's link code
(`/portal/practices/{practiceLinkId}/pre-registrations`, D96), which opens the form to anyone
holding it: every logged path, here, in core's lines and in nginx, shows `/portal/practices/…`
in its place.
"""

import logging
import re

from fastapi import FastAPI

from app.core.config import Settings

ACCESS_LOGGER = "uvicorn.access"
# Everything after the first "?": never logged.
QUERY = re.compile(r"\?.*$", re.DOTALL)
# Everything after a "/dicomweb/" segment (D132): never logged.
DICOMWEB = re.compile(r"(/dicomweb)/[^?]*")
# The practice's pre-registration link code (D96): never logged.
PRACTICE_LINK = re.compile(r"(/portal/practices)/[^/?]+")


def loggable_path(path: str) -> str:
    """The path as core logs it: no query, no DICOMweb UIDs, no pre-registration link code."""
    path = DICOMWEB.sub(r"\1/…", QUERY.sub("?…", path, count=1), count=1)
    return PRACTICE_LINK.sub(r"\1/…", path, count=1)


class DropSecretQueries(logging.Filter):
    """uvicorn.access records carry (client, method, path with query, HTTP version, status)."""

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        if isinstance(args, tuple) and len(args) >= 3 and isinstance(args[2], str):
            path = loggable_path(args[2])
            if path != args[2]:
                record.args = (*args[:2], path, *args[3:])
        return True


def register(app: FastAPI, settings: Settings) -> None:
    logger = logging.getLogger(ACCESS_LOGGER)
    if not any(isinstance(f, DropSecretQueries) for f in logger.filters):
        logger.addFilter(DropSecretQueries())
