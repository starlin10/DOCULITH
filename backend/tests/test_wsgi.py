"""Deployment-specific Waitress binding settings."""

import importlib
import sys
from types import ModuleType


try:
    import waitress  # noqa: F401
except ModuleNotFoundError:
    # The binding tests exercise configuration only; no server is started.
    waitress_stub = ModuleType("waitress")
    waitress_stub.serve = lambda *args, **kwargs: None
    sys.modules["waitress"] = waitress_stub

wsgi = importlib.import_module("wsgi")


def test_render_binds_to_platform_host_and_port(monkeypatch):
    captured = {}
    monkeypatch.setenv("RENDER", "true")
    monkeypatch.setenv("PORT", "10000")
    monkeypatch.delenv("WAITRESS_HOST", raising=False)
    monkeypatch.delenv("WAITRESS_PORT", raising=False)
    monkeypatch.delenv("WAITRESS_THREADS", raising=False)
    monkeypatch.setattr(wsgi.app, "config", {**wsgi.app.config, "APP_ENV": "production"})
    monkeypatch.setattr(wsgi, "serve", lambda app, **kwargs: captured.update(kwargs))

    wsgi.main()

    assert captured["host"] == "0.0.0.0"
    assert captured["port"] == 10000
    assert captured["expose_tracebacks"] is False
