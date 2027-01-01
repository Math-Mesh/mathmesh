"""Operator-only loopback signed job gateway. No proof executor or public ingress."""

import argparse
import asyncio
from contextlib import closing
import hashlib
import json
from pathlib import Path
import re
import secrets
import sqlite3
import time

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi import FastAPI, Request, HTTPException
from fastapi.responses import JSONResponse

from verifier import scheduler

MAX_FRAME = 49152


def read_private(path, maximum):
    path = Path(path)
    if path.is_symlink() or not path.is_file() or path.stat().st_mode & 0o077:
        raise ValueError("Private configuration must be a non-symlink file with mode 0600")
    with path.open("rb") as source:
        raw = source.read(maximum + 1)
    if len(raw) > maximum:
        raise ValueError("Private configuration limit")
    return raw


def strict_json(raw):
    def unique(pairs):
        value = {}
        for key, item in pairs:
            if key in value:
                raise ValueError("Duplicate field")
            value[key] = item
        return value

    value = json.loads(
        raw, object_pairs_hook=unique, parse_constant=lambda _: (_ for _ in ()).throw(ValueError())
    )
    stack = [(value, 0)]
    nodes = 0
    while stack:
        item, depth = stack.pop()
        nodes += 1
        if depth > 8 or nodes > 256:
            raise ValueError("Structure limit")
        if type(item) is dict:
            stack.extend((child, depth + 1) for child in item.values())
        elif type(item) is list:
            stack.extend((child, depth + 1) for child in item)
    return value


def create_app(database, dispatcher_key, image_id, credentials, clock=time.time):
    database = Path(database).resolve(strict=True)
    if not isinstance(dispatcher_key, Ed25519PrivateKey):
        raise ValueError("Dispatcher private key required")
    if not re.fullmatch(r"sha256:[a-f0-9]{64}", image_id):
        raise ValueError("Immutable image required")
    if type(credentials) is not dict or not credentials or len(credentials) > 16:
        raise ValueError("Configure 1–16 approved workers")
    credentials = dict(credentials)
    for worker, digest in credentials.items():
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,80}", worker) or not re.fullmatch(
            r"[a-f0-9]{64}", digest
        ):
            raise ValueError("Invalid worker credential configuration")
    with closing(scheduler.connect(database)) as c:
        scheduler.initialize(c)
        c.executescript(
            """CREATE TABLE IF NOT EXISTS gateway_usage(worker TEXT NOT NULL, minute INTEGER NOT NULL, calls INTEGER NOT NULL, PRIMARY KEY(worker,minute));"""
        )
        known = {
            row["id"]: row["public_key"]
            for row in c.execute("SELECT id,public_key FROM signed_workers WHERE enabled=1")
        }
        if set(credentials) - set(known):
            raise ValueError("Worker signing identities must be registered first")
        if any(
            hashlib.sha256(dispatcher_key.public_key().public_bytes_raw()).digest()
            == hashlib.sha256(key).digest()
            for key in known.values()
        ):
            raise ValueError("Separate dispatch and worker keys required")
    app = FastAPI(
        title="MathMesh private signed worker gateway",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )

    @app.middleware("http")
    async def boundary(request, call_next):
        # This development listener is never enabled for remote ingress or proxy trust.
        if request.client is None or request.client.host not in ("127.0.0.1", "::1", "testclient"):
            return JSONResponse({"detail": "Loopback worker transport only"}, status_code=403)
        raw = bytearray()
        try:
            async with asyncio.timeout(5):
                async for chunk in request.stream():
                    if len(raw) + len(chunk) > MAX_FRAME:
                        return JSONResponse({"detail": "Worker frame limit"}, status_code=413)
                    raw.extend(chunk)
        except TimeoutError:
            return JSONResponse({"detail": "Worker upload deadline"}, status_code=408)
        except Exception:
            return JSONResponse({"detail": "Incomplete worker frame"}, status_code=400)
        request._body = bytes(raw)
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    def authorize(request, worker, c):
        supplied = request.headers.get("Authorization", "")
        digest = (
            hashlib.sha256(supplied[7:].encode()).hexdigest()
            if supplied.startswith("Bearer ") and len(supplied) <= 263
            else "0" * 64
        )
        expected = credentials.get(worker, "f" * 64)
        if not secrets.compare_digest(digest, expected) or worker not in credentials:
            raise HTTPException(401, "Invalid worker credentials")
        instant = int(clock())
        with scheduler.transaction(c):
            if not c.execute(
                "SELECT 1 FROM signed_workers WHERE id=? AND enabled=1", (worker,)
            ).fetchone():
                raise HTTPException(401, "Invalid worker credentials")
            minute = instant // 60
            count = c.execute(
                "SELECT calls FROM gateway_usage WHERE worker=? AND minute=?", (worker, minute)
            ).fetchone()
            if count and count["calls"] >= 30:
                raise HTTPException(429, "Worker request quota exceeded")
            c.execute("DELETE FROM gateway_usage WHERE minute<?", (minute - 1,))
            c.execute(
                "INSERT INTO gateway_usage VALUES(?,?,1) ON CONFLICT(worker,minute) DO UPDATE SET calls=calls+1",
                (worker, minute),
            )
        return instant

    async def frame(request):
        try:
            value = strict_json(await request.body())
            if type(value) is not dict:
                raise ValueError()
            return value
        except (ValueError, UnicodeError, RecursionError):
            raise HTTPException(422, "Invalid worker frame") from None

    @app.post("/v1/workers/{worker}/job")
    async def job(worker: str, request: Request):
        with closing(scheduler.connect(database)) as c:
            instant = authorize(request, worker, c)
            value = await frame(request)
            if value:
                raise HTTPException(422, "Job request takes no fields")
            try:
                return scheduler.resume(c, worker, dispatcher_key.public_key(), image_id, instant)
            except ValueError:
                pass
            try:
                return scheduler.dispatch(c, worker, dispatcher_key, image_id, instant)
            except scheduler.DispatchBudgetExceeded:
                raise HTTPException(
                    429,
                    "Daily dispatch budget exhausted",
                    headers={"Retry-After": str(86400 - instant % 86400)},
                ) from None
            except ValueError:
                try:
                    return scheduler.resume(
                        c, worker, dispatcher_key.public_key(), image_id, instant
                    )
                except ValueError:
                    raise HTTPException(
                        409, "No dispatch available; inspect lease or retry budget"
                    ) from None

    @app.post("/v1/workers/{worker}/receipt")
    async def receipt(worker: str, request: Request):
        with closing(scheduler.connect(database)) as c:
            authorize(request, worker, c)
            value = await frame(request)
            if (
                set(value) != {"job_id"}
                or type(value["job_id"]) is not str
                or not re.fullmatch(r"[a-f0-9]{32}", value["job_id"])
            ):
                raise HTTPException(422, "Invalid receipt identity")
            stored = c.execute(
                "SELECT id,state,result_sha256,expires FROM signed_jobs WHERE id=? AND worker=?",
                (value["job_id"], worker),
            ).fetchone()
            if not stored:
                raise HTTPException(404, "Unknown worker receipt")
            return dict(stored)

    @app.post("/v1/workers/{worker}/result")
    async def result(worker: str, request: Request):
        with closing(scheduler.connect(database)) as c:
            instant = authorize(request, worker, c)
            value = await frame(request)
            if (
                set(value) != {"envelope", "diagnostics"}
                or type(value["envelope"]) is not dict
                or type(value["envelope"].get("payload")) is not dict
                or value["envelope"]["payload"].get("worker_id") != worker
            ):
                raise HTTPException(422, "Result is not scoped to this worker")
            try:
                return scheduler.finalize(
                    c,
                    value["envelope"],
                    value["diagnostics"],
                    instant,
                    dispatcher_public=dispatcher_key.public_key(),
                    image_id=image_id,
                )
            except (ValueError, RuntimeError):
                raise HTTPException(
                    409, "Result refused; inspect lease, authority, evidence or terminal state"
                ) from None

    return app


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", required=True, type=Path)
    parser.add_argument("--dispatcher-key-file", required=True, type=Path)
    parser.add_argument(
        "--credentials-file",
        required=True,
        type=Path,
        help="0600 JSON mapping of registered worker ID to SHA-256 bearer digest",
    )
    parser.add_argument("--image", required=True)
    parser.add_argument("--port", type=int, default=8081)
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535:
        parser.error("Use an unprivileged port")
    try:
        key = Ed25519PrivateKey.from_private_bytes(read_private(args.dispatcher_key_file, 32))
        credentials = strict_json(read_private(args.credentials_file, 8192))
        app = create_app(args.db, key, args.image, credentials)
    except (ValueError, OSError, sqlite3.Error):
        raise SystemExit("Invalid private gateway configuration") from None
    import uvicorn

    uvicorn.run(
        app,
        host="127.0.0.1",
        port=args.port,
        proxy_headers=False,
        access_log=False,
        limit_concurrency=16,
        timeout_keep_alive=2,
    )


if __name__ == "__main__":
    main()
