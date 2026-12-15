"""The image-store client (orthanc.py) against httpx's mock transport, and its settings
(config.py): errors, streaming, STOW-RS, credentials, and the rewrite that keeps the store's
address out of every answer. Synthetic data only."""

from __future__ import annotations

import asyncio
import base64
import json
from typing import Any

import httpx
import pytest

from app.core.errors import InternalError, NotFound, ServiceUnavailable

from .. import config, orthanc
from .dicom_files import uid

STUDY, SERIES, SOP = uid(11), uid(12), uid(13)
ROOT = "/api/v1/imaging-studies/3c4d5e6f-7a8b-4c9d-8e0f-1a2b3c4d5e6f/dicomweb"
STORE = "http://orthanc:8042/dicom-web"
TEST_SECRET = "test-only-orthanc-password"  # noqa: S105 (a test value, never a real one)
SETTINGS = config.OrthancSettings(url="http://orthanc:8042", username="shri-api",
                                  password=TEST_SECRET, timeout_seconds=5)


def _store(handler: Any) -> orthanc.HttpImageStore:
    return orthanc.HttpImageStore(SETTINGS, transport=httpx.MockTransport(handler))


def run(coroutine: Any) -> Any:
    return asyncio.run(coroutine)


# ------------------------------------------------------------------------------- settings
def test_settings_from_the_environment() -> None:
    found = config.orthanc_settings({"ORTHANC_URL": "http://orthanc:8042/",
                                     "ORTHANC_USERNAME": "shri-api",
                                     "ORTHANC_PASSWORD": TEST_SECRET})
    assert found is not None
    assert found.dicomweb_root == "http://orthanc:8042/dicom-web"
    assert found.auth == ("shri-api", TEST_SECRET)
    assert TEST_SECRET not in repr(found)


def test_no_url_means_not_configured() -> None:
    assert config.orthanc_settings({}) is None


@pytest.mark.parametrize("url", ["ftp://orthanc", "http://user:pw@orthanc:8042",
                                 "http://orthanc:8042/?a=1", "orthanc:8042", "http://"])
def test_settings_refuse_a_bad_url_without_naming_it(url: str) -> None:
    with pytest.raises(config.BadOrthancSetting) as refused:
        config.orthanc_settings({"ORTHANC_URL": url})
    assert url not in str(refused.value)


# -------------------------------------------------------------------------------- reading
def test_reads_with_basic_auth_and_dicom_json() -> None:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=[{"0020000D": {"vr": "UI", "Value": [STUDY]}}])

    assert run(_store(handler).study(STUDY))[0]["0020000D"]["Value"] == [STUDY]
    request = seen[0]
    assert str(request.url) == f"{STORE}/studies?StudyInstanceUID={STUDY}"
    expected = base64.b64encode(f"shri-api:{TEST_SECRET}".encode()).decode()
    assert request.headers["authorization"] == f"Basic {expected}"
    assert request.headers["accept"] == "application/dicom+json"


def test_an_unreachable_store_is_503_without_details() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused to orthanc:8042")

    with pytest.raises(ServiceUnavailable) as failed:
        run(_store(handler).series(STUDY))
    assert "orthanc" not in str(failed.value) and TEST_SECRET not in str(failed.value)
    assert failed.value.headers == {"Retry-After": "5"}


@pytest.mark.parametrize(("status", "error"), [(404, NotFound), (500, ServiceUnavailable),
                                               (401, ServiceUnavailable)])
def test_store_statuses_map_to_ours(status: int, error: type[Exception]) -> None:
    with pytest.raises(error):
        run(_store(lambda r: httpx.Response(status)).series_metadata(STUDY, SERIES))


def test_frames_stream_with_the_stores_multipart_type() -> None:
    boundary = "b0undary"
    body = (f"--{boundary}\r\nContent-Type: application/octet-stream\r\n\r\n".encode()
            + b"\x00\x01" * 100 + f"\r\n--{boundary}--\r\n".encode())
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        content_type = ('multipart/related; type="application/octet-stream"; '
                        f"boundary={boundary}")
        return httpx.Response(200, content=body, headers={"Content-Type": content_type})

    async def read() -> tuple[str, bytes]:
        stream = await _store(handler).frames(STUDY, SERIES, SOP, "1,2",
                                              orthanc.DEFAULT_FRAMES_ACCEPT)
        return stream.content_type, b"".join([chunk async for chunk in stream.body])

    content_type, received = run(read())
    assert content_type.startswith("multipart/related") and received == body
    assert seen[0].url.path == (f"/dicom-web/studies/{STUDY}/series/{SERIES}/instances/{SOP}"
                                "/frames/1,2")
    assert seen[0].headers["accept"] == orthanc.DEFAULT_FRAMES_ACCEPT


@pytest.mark.parametrize("status", [400, 406])
def test_frames_in_a_format_the_store_cant_send_are_406(status: int) -> None:
    async def read() -> None:
        await _store(lambda r: httpx.Response(status)).frames(STUDY, SERIES, SOP, "1", "x")

    with pytest.raises(orthanc.NotAcceptable):
        run(read())


@pytest.mark.parametrize(("header", "expected"), [
    (None, orthanc.DEFAULT_FRAMES_ACCEPT),
    ("*/*", orthanc.DEFAULT_FRAMES_ACCEPT),
    ('multipart/related; type="application/octet-stream"; transfer-syntax=*',
     'multipart/related; type="application/octet-stream"; transfer-syntax=*'),
    ('multipart/related; type="image/jls", multipart/related; type="application/octet-stream"',
     'multipart/related; type="image/jls"'),
])
def test_frames_accept(header: str | None, expected: str) -> None:
    assert orthanc.frames_accept(header) == expected


@pytest.mark.parametrize("header", ["application/json", "image/png", "multipart/related;\r\nX: y"])
def test_frames_accept_refuses_other_types(header: str) -> None:
    with pytest.raises(orthanc.NotAcceptable):
        orthanc.frames_accept(header)


# -------------------------------------------------------------------------------- storing
def test_store_sends_stow_rs_in_batches(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(orthanc, "STOW_BATCH_FILES", 2)
    posts: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        posts.append(request)
        return httpx.Response(200, json={"00081199": {"vr": "SQ", "Value": [{}]}})

    run(_store(handler).store([b"DICOM-1", b"DICOM-2", b"DICOM-3"]))
    assert len(posts) == 2
    first = posts[0]
    assert first.method == "POST" and str(first.url) == f"{STORE}/studies"
    content_type = first.headers["content-type"]
    assert content_type.startswith('multipart/related; type="application/dicom"; boundary=')
    boundary = content_type.rsplit("=", 1)[1]
    assert first.content.count(f"--{boundary}\r\nContent-Type: application/dicom".encode()) == 2
    assert first.content.endswith(f"--{boundary}--\r\n".encode())
    assert b"DICOM-3" in posts[1].content


@pytest.mark.parametrize("response", [
    httpx.Response(200, json={"00081198": {"vr": "SQ", "Value": [{"00081197": {}}]}}),
    httpx.Response(202, json={}),
    httpx.Response(409),
])
def test_store_fails_when_any_instance_is_refused(response: httpx.Response) -> None:
    with pytest.raises(ServiceUnavailable):
        run(_store(lambda r: response).store([b"DICOM-1"]))


# ------------------------------------------------------------------------------ rewriting
def _metadata() -> list[dict[str, Any]]:
    frames = f"{STORE}/studies/{STUDY}/series/{SERIES}/instances/{SOP}/frames/1"
    return [{
        "00080018": {"vr": "UI", "Value": [SOP]},
        "00081190": {"vr": "UR", "Value": [f"{STORE}/studies/{STUDY}"]},
        "7FE00010": {"vr": "OW", "BulkDataURI": frames},
        "00420011": {"vr": "OB", "BulkDataURI": f"{STORE}/studies/{STUDY}/bulk/00420011"},
        "00081140": {"vr": "SQ", "Value": [{
            "00081155": {"vr": "UI", "Value": [SOP]},
            "00091001": {"vr": "OB", "BulkDataURI": "http://localhost:8042/other/frames/1"},
        }]},
    }]


def test_rewrite_points_frames_at_the_proxy_and_drops_every_other_store_address() -> None:
    rewritten = orthanc.rewrite_metadata(_metadata(), STUDY, ROOT)
    instance = rewritten[0]
    assert instance["7FE00010"]["BulkDataURI"] == (
        f"{ROOT}/studies/{STUDY}/series/{SERIES}/instances/{SOP}/frames/1")
    assert "00081190" not in instance
    assert instance["00420011"] == {"vr": "OB"}
    assert instance["00081140"]["Value"][0]["00091001"] == {"vr": "OB"}
    body = orthanc.assert_no_store_address(rewritten, "orthanc:8042")
    assert b"orthanc" not in body and b"localhost" not in body
    assert json.loads(body) == rewritten


def test_frames_of_another_study_are_not_rewritten_to_ours() -> None:
    other = uid(99)
    data = [{"7FE00010": {"vr": "OW", "BulkDataURI":
                          f"{STORE}/studies/{other}/series/{SERIES}/instances/{SOP}/frames/1"}}]
    assert orthanc.rewrite_metadata(data, STUDY, ROOT)[0]["7FE00010"] == {"vr": "OW"}


def test_a_left_over_store_address_fails_closed() -> None:
    with pytest.raises(InternalError):
        orthanc.assert_no_store_address([{"00081030": {"vr": "LO", "Value": ["orthanc:8042"]}}],
                                        "orthanc:8042")


# ------------------------------------------------------------------ one whole file (#635 W7)
def _instance(response: httpx.Response) -> bytes:
    store = orthanc.HttpImageStore(SETTINGS, httpx.MockTransport(lambda request: response))
    return asyncio.run(store.instance("2.25.1", "2.25.2", "2.25.3"))


def test_one_instance_is_read_out_of_its_multipart_answer() -> None:
    data = b"\x00" * 128 + b"DICM\r\n--not-the-mark\r\n\r\n\x10"
    kind = {"content-type": 'multipart/related; type="application/dicom"; boundary=mark'}
    part = b"--mark\r\nContent-Type: application/dicom\r\n\r\n" + data + b"\r\n"
    assert _instance(httpx.Response(200, content=part + b"--mark--\r\n", headers=kind)) == data
    for wrong in (httpx.Response(200, content=data, headers={"content-type": "application/dicom"}),
                  httpx.Response(200, content=part, headers=kind),
                  httpx.Response(200, content=part + part + b"--mark--\r\n", headers=kind),
                  httpx.Response(500)):
        with pytest.raises(ServiceUnavailable):
            _instance(wrong)
    with pytest.raises(NotFound):
        _instance(httpx.Response(404))


def test_an_instance_over_the_limit_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(orthanc, "MAX_INSTANCE_BYTES", 100)
    kind = {"content-type": 'multipart/related; type="application/dicom"; boundary=mark'}
    with pytest.raises(ServiceUnavailable):
        _instance(httpx.Response(200, content=b"--mark\r\n\r\n" + b"x" * 200 + b"\r\n--mark--",
                                 headers=kind))
