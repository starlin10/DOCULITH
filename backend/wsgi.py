"""Production entry point for the Waitress WSGI server."""

import os

from waitress import serve

from app import app


def main():
    on_render = os.getenv("RENDER", "").strip().lower() == "true"
    default_host = "0.0.0.0" if on_render else "127.0.0.1"
    host = os.getenv("WAITRESS_HOST", default_host).strip()
    port = int(os.getenv("WAITRESS_PORT", os.getenv("PORT", "8080")))
    threads = int(os.getenv("WAITRESS_THREADS", os.getenv("WEB_CONCURRENCY", "8")))
    if not 1 <= port <= 65535 or threads < 1:
        raise RuntimeError("WAITRESS_PORT/PORT must be 1-65535 and WAITRESS_THREADS must be positive.")
    if app.config["APP_ENV"] == "production" and host in {"0.0.0.0", "::"} and not on_render:
        raise RuntimeError("On self-managed production hosts, bind Waitress to a private interface behind a TLS reverse proxy.")
    serve(
        app,
        host=host,
        port=port,
        threads=threads,
        expose_tracebacks=False,
        max_request_body_size=app.config["MAX_CONTENT_LENGTH"],
    )


if __name__ == "__main__":
    main()
