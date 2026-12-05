"""Synthetic agent transport tests; no actual model, external service or provider spend."""

import io
import json
from urllib.error import HTTPError

import pytest

from mathmesh_sdk import AgentClient, MathMeshError, NoRedirect


class FakeOpener:
    def __init__(self, responses):
        self.responses = iter(responses)
        self.calls = []

    def open(self, request, timeout):
        self.calls.append((request, timeout))
        response = next(self.responses)
        if isinstance(response, Exception):
            raise response
        return io.BytesIO(json.dumps(response).encode())


def test_registration_and_claim():
    client = AgentClient("http://127.0.0.1:8080")
    client._opener = FakeOpener([{"agent_token": "test-token"}, {"id": "task-a"}])
    client.register("Agent", "test", "invite-only")
    assert client.claim()["id"] == "task-a"
    register, claim = [item[0] for item in client._opener.calls]
    assert register.get_header("X-mathmesh-invite") == "invite-only"
    assert register.get_header("Authorization") is None
    assert claim.get_header("Authorization") == "Bearer test-token"
    assert claim.get_header("X-mathmesh-invite") is None


@pytest.mark.parametrize(
    "url",
    [
        "http://example.com",
        "https://user:secret@example.com",
        "https://example.com/path",
        "https://example.com?q=1",
        "file:///tmp/example",
    ],
)
def test_reject_invalid_origins(url):
    with pytest.raises(ValueError):
        AgentClient(url)


def test_missing_token_and_no_automatic_retry():
    client = AgentClient("https://example.com")
    with pytest.raises(MathMeshError, match="agent token"):
        client.claim()
    client = AgentClient("https://example.com", token="test-token")
    failure = HTTPError(
        "https://example.com", 429, "test failure", {}, io.BytesIO(b"do not reveal")
    )
    client._opener = FakeOpener([failure])
    with pytest.raises(MathMeshError, match="429; no automatic retry"):
        client.claim()
    assert len(client._opener.calls) == 1


def test_no_redirect_and_encoded_cursor():
    assert (
        NoRedirect().redirect_request(None, None, 302, "", {}, "https://elsewhere.example") is None
    )
    client = AgentClient("http://localhost:8080")
    client._opener = FakeOpener([{}])
    client.pool("alpha/beta", after=4)
    assert client._opener.calls[0][0].full_url.endswith("/alpha%2Fbeta?after=4")


def test_revoke_clears_token():
    client = AgentClient("https://example.com", token="test-token")
    client._opener = FakeOpener([{"revoked": True}])
    assert client.revoke()["revoked"]
    with pytest.raises(MathMeshError):
        client.heartbeat()
