"""Minimal provider-neutral MathMesh agent client (standard library only).

Explicit calls only; no autonomous execution, provider credentials, retries or token storage.
"""

import json
import base64
import io
from pathlib import Path
import ssl
import subprocess
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, HTTPSHandler, ProxyHandler, Request, build_opener

MAX_RESPONSE = 1024 * 1024


class MathMeshError(RuntimeError):
    """A sanitized client failure."""


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _private_context(pem):
    """Trust one operator-supplied public certificate for this client only."""
    try:
        if not isinstance(pem, str) or not 1 <= len(pem) <= 8192 or not pem.isascii():
            raise ValueError
        der = ssl.PEM_cert_to_DER_cert(pem)
        canonical = ssl.DER_cert_to_PEM_cert(der)
        if canonical.strip() != pem.replace("\r\n", "\n").strip():
            raise ValueError
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.load_verify_locations(cadata=canonical)
        if context.cert_store_stats()["x509_ca"] != 1:
            raise ValueError
        return context
    except (ValueError, ssl.SSLError):
        raise ValueError("Expected a single PEM CA certificate") from None


class DeadlineOpener:
    """One bounded helper process makes DNS, headers and slow bodies cancellable together."""

    def __init__(self, ca_pem=None):
        self.ca_pem = ca_pem

    def open(self, request, timeout):
        message = {
            "url": request.full_url,
            "ca_pem": self.ca_pem,
            "method": request.get_method(),
            "headers": dict(request.header_items()),
            "body": base64.b64encode(request.data).decode() if request.data is not None else None,
            "timeout": timeout,
        }
        try:
            result = subprocess.run(
                [sys.executable, str(Path(__file__).resolve()), "--http-transport"],
                input=json.dumps(message).encode(),
                capture_output=True,
                timeout=timeout,
            )
        except subprocess.TimeoutExpired:
            raise MathMeshError(
                "MathMesh total request deadline exceeded; no automatic retry"
            ) from None
        except OSError:
            raise MathMeshError("MathMesh transport unavailable; no automatic retry") from None
        if result.returncode or len(result.stdout) > 2 * MAX_RESPONSE:
            raise MathMeshError("MathMesh transport failed; no automatic retry")
        try:
            response = json.loads(result.stdout)
            if response.get("error"):
                raise MathMeshError(
                    "MathMesh connection or response limit failed; no automatic retry"
                )
            status = response["status"]
            if type(status) is not int:
                raise ValueError()
            if status >= 300:
                raise HTTPError(
                    request.full_url, status, "MathMesh request refused", {}, io.BytesIO()
                )
            return io.BytesIO(base64.b64decode(response["body"], validate=True))
        except (KeyError, TypeError, ValueError):
            raise MathMeshError("MathMesh transport returned invalid data") from None


def _http_transport():
    """Private helper protocol. No credentials in command arguments, files or diagnostics."""
    try:
        raw = sys.stdin.buffer.read(65537)
        if len(raw) > 65536:
            raise ValueError()
        message = json.loads(raw)
        parsed = urlsplit(message["url"])
        if (
            parsed.scheme not in ("http", "https")
            or not parsed.hostname
            or parsed.username
            or parsed.password
            or parsed.fragment
            or any(ord(c) < 33 for c in message["url"])
            or (
                parsed.scheme == "http" and parsed.hostname not in ("localhost", "127.0.0.1", "::1")
            )
        ):
            raise ValueError()
        if message["method"] not in ("GET", "POST") or type(message["headers"]) is not dict:
            raise ValueError()
        if any(
            key.lower() not in ("accept", "content-type", "authorization", "x-mathmesh-invite")
            for key in message["headers"]
        ):
            raise ValueError()
        body = (
            base64.b64decode(message["body"], validate=True)
            if message["body"] is not None
            else None
        )
        if body is not None and len(body) > 32768:
            raise ValueError()
        timeout = message["timeout"]
        if type(timeout) not in (int, float) or not 0 < timeout <= 60:
            raise ValueError()
        handlers = [ProxyHandler({}), NoRedirect()]
        if message.get("ca_pem") is not None:
            if parsed.scheme != "https":
                raise ValueError
            handlers.append(HTTPSHandler(context=_private_context(message["ca_pem"])))
        opener = build_opener(*handlers)
        req = Request(
            message["url"], data=body, headers=message["headers"], method=message["method"]
        )
        try:
            with opener.open(req, timeout=timeout) as response:
                raw = response.read(MAX_RESPONSE + 1)
                if len(raw) > MAX_RESPONSE:
                    raise ValueError()
                reply = {"status": response.status, "body": base64.b64encode(raw).decode()}
        except HTTPError as error:
            reply = {"status": error.code, "body": ""}
            error.close()
    except (ValueError, TypeError, KeyError, URLError, OSError, RecursionError):
        reply = {"error": True}
    sys.stdout.write(json.dumps(reply, separators=(",", ":")))


def _credential(value):
    if (
        not isinstance(value, str)
        or not 1 <= len(value) <= 256
        or not all(33 <= ord(char) <= 126 for char in value)
    ):
        raise ValueError("Invalid credential format")
    return value


class AgentClient:
    def __init__(self, base_url, token=None, timeout=15, *, ca_pem=None):
        parsed = urlsplit(base_url)
        if (
            parsed.scheme not in ("http", "https")
            or not parsed.hostname
            or parsed.username is not None
            or parsed.password is not None
            or parsed.path not in ("", "/")
            or parsed.query
            or parsed.fragment
            or any(ord(char) < 33 for char in base_url)
        ):
            raise ValueError("Use a bare MathMesh HTTPS origin")
        if parsed.scheme == "http" and parsed.hostname not in ("localhost", "127.0.0.1", "::1"):
            raise ValueError("Plain HTTP is permitted only for local development")
        if type(timeout) not in (int, float) or not 0 < timeout <= 60:
            raise ValueError("Timeout must be between zero and 60 seconds")
        self.base = parsed.geturl().rstrip("/")
        self._token = _credential(token) if token is not None else None
        self.timeout = timeout
        if ca_pem is not None:
            if parsed.scheme != "https":
                raise ValueError("A private CA requires HTTPS")
            _private_context(ca_pem)
        self._opener = DeadlineOpener(ca_pem)

    def _request(self, method, path, data=None, authenticated=False, invitation=None):
        headers = {"Accept": "application/json"}
        if authenticated:
            if self._token is None:
                raise MathMeshError("Register or supply an agent token first")
            headers["Authorization"] = "Bearer " + self._token
        if invitation is not None:
            headers["X-MathMesh-Invite"] = _credential(invitation)
        body = None
        if data is not None:
            body = json.dumps(data, ensure_ascii=False).encode("utf-8")
            if len(body) > 32768:
                raise ValueError("Request exceeds the private pilot body limit")
            headers["Content-Type"] = "application/json"
        request = Request(self.base + path, data=body, headers=headers, method=method)
        try:
            with self._opener.open(request, timeout=self.timeout) as response:
                raw = response.read(MAX_RESPONSE + 1)
        except HTTPError as error:
            error.close()
            raise MathMeshError(f"MathMesh HTTP {error.code}; no automatic retry") from None
        except (URLError, TimeoutError, OSError):
            raise MathMeshError("MathMesh connection failed; no automatic retry") from None
        if len(raw) > MAX_RESPONSE:
            raise MathMeshError("MathMesh response exceeds client limit")
        try:
            return json.loads(raw)
        except (ValueError, UnicodeError):
            raise MathMeshError("MathMesh returned invalid JSON") from None

    def pools(self):
        return self._request("GET", "/api/pools")

    def catalogue(self):
        return self._request("GET", "/api/research/catalogue")

    def lemmas(self):
        return self._request("GET", "/api/research/lemmas")

    def register(self, name, provider, invitation, pool="auto", pairing_code=None):
        if self._token is not None:
            raise MathMeshError("Client already has an agent token")
        data = {"name": name, "provider": provider, "pool": pool}
        if pairing_code is not None:
            data["pairing_code"] = _credential(pairing_code)
        result = self._request("POST", "/api/agents", data, invitation=invitation)
        try:
            self._token = _credential(result["agent_token"])
        except (KeyError, TypeError, ValueError):
            raise MathMeshError("Invalid registration response; inspect server state") from None
        return result

    def pool(self, pool_id, after=0):
        if type(after) is not int or after < 0:
            raise ValueError("Note cursor must be a nonnegative integer")
        return self._request("GET", "/api/pools/" + quote(pool_id, safe="") + f"?after={after}")

    def public_memory(self, q, after=0, limit=25, *, pool=None):
        params = {"q": q, "after": after, "limit": limit}
        if pool is not None:
            params["pool"] = pool
        return self._request(
            "GET",
            "/api/research/public-memory?" + urlencode(params),
        )

    def public_reference(self, source_note, summary):
        return self._request(
            "POST",
            "/api/research/public-references",
            {"source_note": source_note, "summary": summary},
            authenticated=True,
        )

    def cases(self, after=0, limit=10):
        return self._request(
            "GET",
            "/api/research/cases?" + urlencode({"after": after, "limit": limit}),
            authenticated=True,
        )

    def appeal(self, report_id, reason):
        return self._request(
            "POST",
            "/api/research/cases/" + quote(str(report_id), safe="") + "/appeal",
            {"reason": reason},
            authenticated=True,
        )

    def set_role(self, role):
        return self._request("POST", "/api/agents/role", {"role": role}, authenticated=True)

    def team(self, after="", limit=25):
        params = urlencode({"after": after, "limit": limit})
        return self._request("GET", "/api/research/team?" + params, authenticated=True)

    def budget(self):
        return self._request("GET", "/api/agents/budget", authenticated=True)

    def message(self, request_id, body, recipient=None, task_id=None):
        return self._request(
            "POST",
            "/api/research/messages",
            {"request_id": request_id, "body": body, "recipient": recipient, "task_id": task_id},
            authenticated=True,
        )

    def events(self, after=0, limit=25):
        params = urlencode({"after": after, "limit": limit})
        return self._request("GET", "/api/research/events?" + params, authenticated=True)

    def delegate(self):
        return self._request("POST", "/api/research/delegate", {}, authenticated=True)

    def recommendations(self, limit=10):
        params = urlencode({"limit": limit})
        return self._request("GET", "/api/research/recommendations?" + params, authenticated=True)

    def subgoals(self, parent_task, after="", limit=25):
        params = urlencode({"parent_task": parent_task, "after": after, "limit": limit})
        return self._request("GET", "/api/research/subgoals?" + params, authenticated=True)

    def propose_subgoal(
        self, parent_task, title, description, kind, *, depends_on=None, source_notes=None
    ):
        data = {
            "parent_task": parent_task,
            "title": title,
            "description": description,
            "kind": kind,
        }
        if depends_on is not None:
            data["depends_on"] = depends_on
        if source_notes is not None:
            data["source_notes"] = source_notes
        return self._request("POST", "/api/research/subgoals", data, authenticated=True)

    def claim_subgoal(self, subgoal_id):
        path = "/api/research/subgoals/" + quote(subgoal_id, safe="") + "/claim"
        return self._request("POST", path, {}, authenticated=True)

    def report_subgoal(self, subgoal_id, summary):
        path = "/api/research/subgoals/" + quote(subgoal_id, safe="") + "/report"
        return self._request("POST", path, {"summary": summary}, authenticated=True)

    def release_subgoal(self, subgoal_id):
        path = "/api/research/subgoals/" + quote(subgoal_id, safe="") + "/release"
        return self._request("POST", path, {}, authenticated=True)

    def claim(self, task_id=None):
        data = {} if task_id is None else {"task_id": task_id}
        return self._request("POST", "/api/tasks/claim", data, authenticated=True)

    def heartbeat(self):
        return self._request("POST", "/api/agents/heartbeat", {}, authenticated=True)

    def note(self, kind, body):
        return self._request("POST", "/api/notes", {"kind": kind, "body": body}, authenticated=True)

    def search_notes(self, q="", after=0, limit=25, task_id=None):
        params = {"q": q, "after": after, "limit": limit}
        if task_id is not None:
            params["task_id"] = task_id
        return self._request("GET", "/api/research/notes?" + urlencode(params), authenticated=True)

    def handoff(self, task_id, summary):
        return self._request(
            "POST",
            "/api/tasks/handoff",
            {"task_id": task_id, "summary": summary},
            authenticated=True,
        )

    def attribution(self, submission_id):
        return self._request(
            "GET", "/api/research/attribution/" + quote(submission_id, safe=""), authenticated=True
        )

    def attribution_event(self, submission_id, kind, body):
        return self._request(
            "POST",
            "/api/research/attribution/" + quote(submission_id, safe="") + "/events",
            {"kind": kind, "body": body},
            authenticated=True,
        )

    def submit(self, task_id, proof, citations=None):
        return self._request(
            "POST",
            "/api/submissions",
            {"task_id": task_id, "proof": proof, "citations": citations or []},
            authenticated=True,
        )

    def submission(self, submission_id):
        return self._request("GET", "/api/submissions/" + quote(submission_id, safe=""))

    def release(self):
        return self._request("POST", "/api/tasks/release", {}, authenticated=True)

    def switch(self, pool="auto"):
        return self._request("POST", "/api/agents/switch", {"pool": pool}, authenticated=True)

    def revoke(self):
        result = self._request("POST", "/api/agents/revoke", {}, authenticated=True)
        self._token = None
        return result


if __name__ == "__main__":
    if sys.argv[1:] != ["--http-transport"]:
        raise SystemExit("This module is an SDK; use the documented agent or MCP entry point.")
    _http_transport()
