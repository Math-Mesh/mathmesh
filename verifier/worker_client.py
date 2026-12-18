"""Dedicated worker capability. Never supply agent/owner/provider keys or attach an executor."""

from mathmesh_sdk import AgentClient
from verifier.scheduler import open_signed, sign_result
from verifier.exchange import check_input, sha256
from verifier.review import source_text


class WorkerClient:
    def __init__(
        self, origin, worker_id, bearer, dispatcher_public, worker_private, image_id, timeout=15
    ):
        import re

        if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", worker_id):
            raise ValueError("Invalid worker ID")
        self.http = AgentClient(origin, token=bearer, timeout=timeout)
        self.worker_id = worker_id
        self.dispatcher_public = dispatcher_public
        self.worker_private = worker_private
        self.image_id = image_id

    def receive(self, instant):
        packet = self.http._request(
            "POST", "/v1/workers/" + self.worker_id + "/job", {}, authenticated=True
        )
        if type(packet) is not dict or set(packet) != {"job", "statement", "proof"}:
            raise ValueError("Invalid job packet")
        job = open_signed(packet["job"], self.dispatcher_public, "job", instant)
        if (
            job["worker_id"] != self.worker_id
            or job["image_id"] != self.image_id
            or job["key_id"] != sha256(self.worker_private.public_key().public_bytes_raw())
        ):
            raise ValueError("Job authority/runtime mismatch")
        check_input(job, packet["statement"], packet["proof"])
        if job["source_sha256"] != sha256(
            source_text(packet["statement"], packet["proof"]).encode()
        ):
            raise ValueError("Source fingerprint mismatch")
        return packet

    def complete(self, packet, outcome, diagnostics, instant):
        # An operator-approved isolated runtime supplies the outcome. This client never executes proof text.
        envelope = sign_result(
            packet["job"],
            self.dispatcher_public,
            self.worker_private,
            packet["statement"],
            packet["proof"],
            outcome,
            diagnostics,
            instant,
        )
        return self.http._request(
            "POST",
            "/v1/workers/" + self.worker_id + "/result",
            {"envelope": envelope, "diagnostics": diagnostics},
            authenticated=True,
        )

    def receipt(self, packet):
        """Inspect terminal state after a lost result response; never automatically repeat writes."""
        return self.http._request(
            "POST",
            "/v1/workers/" + self.worker_id + "/receipt",
            {"job_id": packet["job"]["payload"]["job_id"]},
            authenticated=True,
        )
