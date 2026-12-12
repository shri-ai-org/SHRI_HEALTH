"""Where the image store is (D132): Orthanc with its DICOMweb plugin, on the internal network only.

Read from the environment, which the deploy kit fills from OpenBao (Thulasi):

    ORTHANC_URL        e.g. http://orthanc:8042, the internal address; never published, never
                       routed through nginx. No credentials, query or fragment in it.
    ORTHANC_USERNAME   Orthanc's own user for the API (HTTP basic over the internal network).
    ORTHANC_PASSWORD   its password: never logged, never in a response, never in an error.
    ORTHANC_TIMEOUT_SECONDS   optional; 30 by default.

Without ORTHANC_URL the image store is "not configured": every imaging route that needs it
answers 503, so a server without Orthanc fails closed rather than half-working.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from urllib.parse import urlsplit

URL_ENV = "ORTHANC_URL"
USERNAME_ENV = "ORTHANC_USERNAME"
PASSWORD_ENV = "ORTHANC_PASSWORD"  # noqa: S105 (the variable's name, not a password)
TIMEOUT_ENV = "ORTHANC_TIMEOUT_SECONDS"
DEFAULT_TIMEOUT_SECONDS = 30.0
#: The DICOMweb plugin's root under Orthanc's address (its default, "/dicom-web/").
DICOMWEB_PATH = "/dicom-web"


class BadOrthancSetting(ValueError):
    """ORTHANC_URL is not a plain internal http(s) address. Never names the value."""


@dataclass(frozen=True)
class OrthancSettings:
    url: str  # scheme://host[:port][/path], no trailing slash
    username: str | None = None
    password: str | None = field(default=None, repr=False)
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS

    @property
    def dicomweb_root(self) -> str:
        return self.url + DICOMWEB_PATH

    @property
    def auth(self) -> tuple[str, str] | None:
        if self.username and self.password:
            return (self.username, self.password)
        return None


def _check_url(url: str) -> str:
    parts = urlsplit(url)
    if (parts.scheme not in ("http", "https") or not parts.hostname or parts.username
            or parts.password or parts.query or parts.fragment):
        raise BadOrthancSetting(f"{URL_ENV} must be http(s)://host[:port] with no credentials, "
                                "query or fragment")
    return url.rstrip("/")


def orthanc_settings(environ: dict[str, str] | None = None) -> OrthancSettings | None:
    env = os.environ if environ is None else environ
    url = env.get(URL_ENV, "").strip()
    if not url:
        return None
    timeout = DEFAULT_TIMEOUT_SECONDS
    raw_timeout = env.get(TIMEOUT_ENV, "").strip()
    if raw_timeout:
        try:
            timeout = float(raw_timeout)
        except ValueError:
            raise BadOrthancSetting(f"{TIMEOUT_ENV} must be a number of seconds") from None
        if not 1 <= timeout <= 600:
            raise BadOrthancSetting(f"{TIMEOUT_ENV} must be between 1 and 600")
    return OrthancSettings(url=_check_url(url), username=env.get(USERNAME_ENV) or None,
                           password=env.get(PASSWORD_ENV) or None, timeout_seconds=timeout)
