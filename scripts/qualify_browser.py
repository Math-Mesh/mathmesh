"""Exercise the website against disposable loopback data and optional Playwright browsers."""

import argparse
import json
import os
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import tempfile
import threading
import time

import uvicorn

ROOT = Path(__file__).resolve().parents[1]


def qualify(engine):
    # No database, token, URL or agent is supplied by the operator.
    with tempfile.TemporaryDirectory(prefix="mathmesh-browser-") as folder, socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        url = f"http://127.0.0.1:{sock.getsockname()[1]}"
        invitation = secrets.token_urlsafe(32)
        os.environ.update(
            MATHMESH_DB=str(Path(folder) / "ui.db"),
            MATHMESH_URL=url,
            MATHMESH_INVITE_TOKEN=invitation,
            MATHMESH_ADMIN_TOKEN="",
        )
        sys.path.insert(0, str(ROOT))
        import app

        assert Path(app.DB) == Path(folder) / "ui.db"
        server = uvicorn.Server(
            uvicorn.Config(app.app, proxy_headers=False, access_log=False, log_level="error")
        )
        thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        thread.start()
        try:
            deadline = time.monotonic() + 10
            while not server.started:
                if not thread.is_alive() or time.monotonic() > deadline:
                    raise RuntimeError("Disposable browser site did not start")
                time.sleep(0.02)
            env = {
                key: value for key, value in os.environ.items() if not key.startswith("MATHMESH_")
            }
            subprocess.run(
                ["node", str(ROOT / "scripts" / "qualify_browser.cjs"), engine],
                env=env,
                input=json.dumps({"url": url, "invitation": invitation}),
                text=True,
                timeout=150,
                check=True,
            )
        finally:
            server.should_exit = True
            thread.join(10)
            if thread.is_alive():
                raise RuntimeError("Browser fixture failed to stop")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("engines", nargs="+", choices=["chromium", "webkit", "firefox"])
    engines = parser.parse_args().engines
    if len(engines) == 1:
        qualify(engines[0])
    else:
        # The coordinator reads its environment once when imported.
        for engine in engines:
            subprocess.run([sys.executable, str(Path(__file__).resolve()), engine], check=True)
