"""The image store, Orthanc's DICOMweb on the internal network (D132), through httpx.

Only the API talks to it: QIDO-RS for the study and its series, WADO-RS for series metadata and
frames (streamed), STOW-RS for an import. Its credentials come from settings (config.py) and are
sent as HTTP basic auth on the internal network; they never appear in a log, a response or an
error. **Nothing logged here names a URL, a UID or a value**: only which call failed and the
store's status code.

**No store address leaves the API** (``rewrite_metadata``): every ``BulkDataURI`` that points at
frames of this study is rewritten to the proxy's own frames path under ``dicomwebRoot``; any other
bulk-data reference is removed; any attribute whose value is a URL (such as Retrieve URL,
0008,1190) is removed. Then ``assert_no_store_address`` fails closed if the store's host still
appears anywhere in the answer.

Errors: the store unreachable or timing out, or answering 5xx, is ``503 service-unavailable``; a
404 from the store is ``404 not-found``; a media type it can't produce is ``406 not-acceptable``.
"""

from __future__ import annotations

import json
import logging
import re
import uuid
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol
from urllib.parse import quote, urlsplit

import httpx

from app.core.errors import AppError, InternalError, NotFound, ServiceUnavailable

from .config import OrthancSettings

log = logging.getLogger(__name__)

DICOM_JSON = "application/dicom+json"
DEFAULT_FRAMES_ACCEPT = 'multipart/related; type="application/octet-stream"; transfer-syntax=*'
#: What the viewer may ask for in ``Accept`` on frames, passed on as it is (PS3.18 §8.7.3).
ACCEPT_PATTERN = re.compile(
    r'^multipart/related(\s*;\s*[A-Za-z-]+=("[ -~]{1,120}"|[!-~]{1,120}))*$')
MAX_ACCEPT = 500
#: The largest single file the server reads for itself (a CT slice is about half a megabyte).
MAX_INSTANCE_BYTES = 128 * 1024 * 1024
STOW_BATCH_FILES = 100
STOW_BATCH_BYTES = 64 * 1024 * 1024
RETRY_AFTER_SECONDS = "5"
FAILED_SOP_SEQUENCE = "00081198"
FRAMES_PATH = re.compile(
    r"/studies/(?P<study>[0-9.]{1,64})/series/(?P<series>[0-9.]{1,64})"
    r"/instances/(?P<sop>[0-9.]{1,64})/frames/(?P<frames>[0-9]{1,6}(,[0-9]{1,6}){0,99})$")


class NotAcceptable(AppError):
    """406 ``not-acceptable``. Core's errors.py has no 406 class yet; asked of Thulasi (#85).
    Remove this and use core's class once it lands."""

    default_code = "not-acceptable"


def _unavailable() -> ServiceUnavailable:
    return ServiceUnavailable("The image store can't be reached right now",
                              headers={"Retry-After": RETRY_AFTER_SECONDS})


@dataclass
class FrameStream:
    """Frames as the store sends them: its ``Content-Type`` (with the boundary), then the body."""

    content_type: str
    body: AsyncIterator[bytes] = field(repr=False)


class ImageStore(Protocol):
    async def study(self, study_uid: str) -> list[dict[str, Any]]: ...

    async def series(self, study_uid: str) -> list[dict[str, Any]]: ...

    async def series_metadata(self, study_uid: str, series_uid: str
                              ) -> list[dict[str, Any]]: ...

    async def frames(self, study_uid: str, series_uid: str, sop_uid: str, frame_list: str,
                     accept: str) -> FrameStream: ...

    async def instance(self, study_uid: str, series_uid: str, sop_uid: str) -> bytes: ...

    async def store(self, instances: Sequence[bytes]) -> None: ...

    @property
    def host(self) -> str:
        """The store's host, which must never appear in an answer."""
        ...


def frames_accept(header: str | None) -> str:
    """The ``Accept`` passed on for frames: the viewer's, if it is a multipart/related one."""
    if not header:
        return DEFAULT_FRAMES_ACCEPT
    value = header.strip()
    # Clients often list several; the first multipart/related one is used.
    for part in value.split(","):
        candidate = part.strip()
        if len(candidate) <= MAX_ACCEPT and ACCEPT_PATTERN.match(candidate):
            return candidate
    if "*/*" in value:
        return DEFAULT_FRAMES_ACCEPT
    raise NotAcceptable("Frames are sent only as multipart/related")


class HttpImageStore:
    """Orthanc's DICOMweb over httpx. One client per process; ``transport`` is for the tests."""

    def __init__(self, settings: OrthancSettings,
                 transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._root = settings.dicomweb_root
        self._host = urlsplit(settings.url).netloc
        self._client = httpx.AsyncClient(
            auth=settings.auth, timeout=settings.timeout_seconds, transport=transport,
            follow_redirects=False, headers={"Accept": DICOM_JSON})

    @property
    def host(self) -> str:
        return self._host

    async def aclose(self) -> None:
        await self._client.aclose()

    def _url(self, *segments: str) -> str:
        return self._root + "".join("/" + quote(s, safe=",") for s in segments)

    async def _json(self, call: str, *segments: str, params: dict[str, str] | None = None
                    ) -> list[dict[str, Any]]:
        try:
            response = await self._client.get(self._url(*segments), params=params)
        except httpx.HTTPError:
            log.warning("Image store unreachable (%s)", call)
            raise _unavailable() from None
        if response.status_code == 204:
            return []
        if response.status_code == 404:
            raise NotFound()
        if response.status_code != 200:
            log.warning("Image store answered %s (%s)", response.status_code, call)
            raise _unavailable()
        try:
            body = response.json()
        except ValueError:
            log.warning("Image store sent no JSON (%s)", call)
            raise _unavailable() from None
        if not isinstance(body, list) or not all(isinstance(d, dict) for d in body):
            log.warning("Image store sent an unexpected shape (%s)", call)
            raise _unavailable()
        return body

    async def study(self, study_uid: str) -> list[dict[str, Any]]:
        return await self._json("study", "studies", params={"StudyInstanceUID": study_uid})

    async def series(self, study_uid: str) -> list[dict[str, Any]]:
        return await self._json("series", "studies", study_uid, "series")

    async def series_metadata(self, study_uid: str, series_uid: str) -> list[dict[str, Any]]:
        return await self._json("metadata", "studies", study_uid, "series", series_uid,
                                "metadata")

    async def frames(self, study_uid: str, series_uid: str, sop_uid: str, frame_list: str,
                     accept: str) -> FrameStream:
        request = self._client.build_request(
            "GET", self._url("studies", study_uid, "series", series_uid, "instances", sop_uid,
                             "frames", frame_list), headers={"Accept": accept})
        try:
            response = await self._client.send(request, stream=True)
        except httpx.HTTPError:
            log.warning("Image store unreachable (frames)")
            raise _unavailable() from None
        if response.status_code != 200:
            await response.aclose()
            if response.status_code == 404:
                raise NotFound()
            if response.status_code in (400, 406):
                raise NotAcceptable("The image store can't send these frames in that format")
            log.warning("Image store answered %s (frames)", response.status_code)
            raise _unavailable()
        content_type = response.headers.get("content-type", "")
        if not content_type.lower().startswith("multipart/related"):
            await response.aclose()
            log.warning("Image store sent frames that aren't multipart/related")
            raise _unavailable()

        async def body() -> AsyncIterator[bytes]:
            try:
                async for chunk in response.aiter_bytes():
                    yield chunk
            except httpx.HTTPError:
                log.warning("Image store stopped sending frames")
                raise
            finally:
                await response.aclose()

        return FrameStream(content_type=content_type, body=body())

    async def instance(self, study_uid: str, series_uid: str, sop_uid: str) -> bytes:
        """One whole DICOM file (WADO-RS), for the server's own use (stroke CT analysis, #635
        W7); the viewer's proxy never serves it. At most ``MAX_INSTANCE_BYTES``, counted as it
        arrives."""
        url = self._url("studies", study_uid, "series", series_uid, "instances", sop_uid)
        body = bytearray()
        try:
            async with self._client.stream("GET", url, headers={
                    "Accept": 'multipart/related; type="application/dicom"'}) as response:
                if response.status_code == 404:
                    raise NotFound()
                if response.status_code != 200:
                    log.warning("Image store answered %s (instance)", response.status_code)
                    raise _unavailable()
                async for chunk in response.aiter_bytes():
                    body += chunk
                    if len(body) > MAX_INSTANCE_BYTES:
                        log.warning("Image store sent an instance over the size limit")
                        raise _unavailable()
        except httpx.HTTPError:
            log.warning("Image store unreachable (instance)")
            raise _unavailable() from None
        data = _only_part(response.headers.get("content-type", ""), bytes(body))
        if data is None:
            log.warning("Image store sent an instance in an unexpected shape")
            raise _unavailable()
        return data

    async def store(self, instances: Sequence[bytes]) -> None:
        """STOW-RS in batches; any failed instance fails the whole call (the caller's operation
        fails and nothing is written to the chart)."""
        batch: list[bytes] = []
        size = 0
        for data in instances:
            if batch and (len(batch) >= STOW_BATCH_FILES or size + len(data) > STOW_BATCH_BYTES):
                await self._stow(batch)
                batch, size = [], 0
            batch.append(data)
            size += len(data)
        if batch:
            await self._stow(batch)

    async def _stow(self, batch: Sequence[bytes]) -> None:
        boundary = uuid.uuid4().hex
        parts = [b"".join((f"--{boundary}\r\nContent-Type: application/dicom\r\n\r\n".encode(),
                           data, b"\r\n")) for data in batch]
        body = b"".join(parts) + f"--{boundary}--\r\n".encode()
        content_type = f'multipart/related; type="application/dicom"; boundary={boundary}'
        try:
            response = await self._client.post(self._url("studies"), content=body,
                                               headers={"Content-Type": content_type})
        except httpx.HTTPError:
            log.warning("Image store unreachable (store)")
            raise _unavailable() from None
        if response.status_code != 200:
            log.warning("Image store answered %s (store)", response.status_code)
            raise _unavailable()
        try:
            result = response.json()
        except ValueError:
            result = {}
        if isinstance(result, dict) and result.get(FAILED_SOP_SEQUENCE, {}).get("Value"):
            log.warning("Image store refused some instances (store)")
            raise _unavailable()


# ------------------------------------------------------------------------------- rewriting
def _looks_like_url(value: object) -> bool:
    return isinstance(value, str) and value.lower().startswith(("http://", "https://", "//"))


def _proxy_frames(uri: str, study_uid: str, proxy_root: str) -> str | None:
    """The proxy's frames path for a store URI to frames of this study, else None."""
    path = urlsplit(uri).path
    match = FRAMES_PATH.search(path)
    if match is None or match["study"] != study_uid:
        return None
    return (f"{proxy_root}/studies/{match['study']}/series/{match['series']}"
            f"/instances/{match['sop']}/frames/{match['frames']}")


def _rewrite_dataset(dataset: dict[str, Any], study_uid: str, proxy_root: str) -> None:
    for tag in list(dataset):
        attribute = dataset[tag]
        if not isinstance(attribute, dict):
            del dataset[tag]
            continue
        if "BulkDataURI" in attribute:
            target = _proxy_frames(str(attribute["BulkDataURI"]), study_uid, proxy_root)
            if target is None:
                del attribute["BulkDataURI"]
            else:
                attribute["BulkDataURI"] = target
        values = attribute.get("Value")
        if isinstance(values, list):
            if any(_looks_like_url(v) for v in values):
                del dataset[tag]
                continue
            for item in values:
                if isinstance(item, dict):
                    _rewrite_dataset(item, study_uid, proxy_root)


def rewrite_metadata(datasets: list[dict[str, Any]], study_uid: str, proxy_root: str
                     ) -> list[dict[str, Any]]:
    """The store's DICOM JSON with no store address left in it (changed in place, returned)."""
    for dataset in datasets:
        _rewrite_dataset(dataset, study_uid, proxy_root)
    return datasets


def assert_no_store_address(datasets: list[dict[str, Any]], host: str) -> bytes:
    """The answer's bytes; a 500 (logged without details) if the store's host is in them."""
    body = json.dumps(datasets, separators=(",", ":")).encode()
    if host and host.encode() in body:
        log.error("An image-store address was left in a DICOMweb answer; nothing was sent")
        raise InternalError()
    return body


_BOUNDARY = re.compile(r'boundary="?([^";,\s]{1,200})"?', re.I)


def _only_part(content_type: str, body: bytes) -> bytes | None:
    """The single part of a multipart/related answer, or None when it isn't exactly one."""
    found = _BOUNDARY.search(content_type)
    if found is None or not content_type.lower().startswith("multipart/related"):
        return None
    mark = b"--" + found[1].encode()
    start, end = body.find(mark), body.rfind(b"\r\n" + mark + b"--")
    headers_end = body.find(b"\r\n\r\n", start)
    if start < 0 or headers_end < 0 or end < headers_end + 4:
        return None
    part = body[headers_end + 4:end]
    return None if b"\r\n" + mark + b"\r\n" in part else part
