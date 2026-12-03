from scripts import container_smoke


def test_readiness_retries_connection_reset_during_container_startup(monkeypatch):
    results = iter([ConnectionResetError("Container is starting"), {"status": "ok"}])

    def request(_path):
        result = next(results)
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(container_smoke, "request", request)
    monkeypatch.setattr(container_smoke.time, "sleep", lambda _: None)
    container_smoke.healthy()
