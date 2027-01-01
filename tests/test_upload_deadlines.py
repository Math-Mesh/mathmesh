"""Exercise streamed request admission without wall-clock sleeps or a live listener."""

import asyncio

from fastapi import Request, Response
import pytest

import app


def upload(receive, version="1.1"):
    return Request(
        {
            "type": "http",
            "method": "POST",
            "path": "/api/notes",
            "headers": [],
            "http_version": version,
        },
        receive=receive,
    )


async def unexpected_handler(request):
    pytest.fail("A rejected body must not reach a handler")


def test_stalled_upload_stops_before_dispatch(monkeypatch):
    # An immediate timeout fires on the next event loop tick. Deliver two
    # synchronous chunks first, then simulate a stalled transport.
    monkeypatch.setattr(app, "UPLOAD_SECONDS", 0)
    chunks = iter((b"private", b" content"))
    cancelled = []

    async def receive():
        chunk = next(chunks, None)
        if chunk is None:
            try:
                await asyncio.sleep(0)
            finally:
                cancelled.append(True)
            pytest.fail("Stalled receive was not cancelled")
        return {"type": "http.request", "body": chunk, "more_body": True}

    result = asyncio.run(app.private_alpha_boundary(upload(receive), unexpected_handler))
    assert result.status_code == 408 and cancelled == [True]
    assert result.headers["connection"] == "close"
    assert result.headers["cache-control"] == "no-store"
    assert b"private" not in result.body


@pytest.mark.parametrize("version", ["1.1", "2"])
def test_disconnected_body_never_reaches_handler(version):
    messages = iter(
        [
            {"type": "http.request", "body": b"private", "more_body": True},
            {"type": "http.disconnect"},
        ]
    )

    async def receive():
        return next(messages)

    result = asyncio.run(app.private_alpha_boundary(upload(receive, version), unexpected_handler))
    assert result.status_code == 400 and b"private" not in result.body
    assert ("connection" in result.headers) == (version == "1.1")


def test_complete_body_is_replayed_outside_upload_deadline(monkeypatch):
    monkeypatch.setattr(app, "UPLOAD_SECONDS", 0)
    messages = iter(
        [
            {"type": "http.request", "body": b"one", "more_body": True},
            {"type": "http.request", "body": b"two"},
        ]
    )

    async def receive():
        return next(messages)

    async def handler(request):
        await asyncio.sleep(0)
        return Response(await request.body())

    result = asyncio.run(app.private_alpha_boundary(upload(receive), handler))
    assert result.status_code == 200 and result.body == b"onetwo"
    assert result.headers["cache-control"] == "no-store"


def test_server_cancellation_is_not_a_client_timeout():
    async def receive():
        raise asyncio.CancelledError()

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(app.private_alpha_boundary(upload(receive), unexpected_handler))
