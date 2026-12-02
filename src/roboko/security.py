"""Protections for a local web server without logins.

The UI can start runs against real applications, so it must only be driven from itself:
- Host check: stops DNS-rebinding (a hostile domain resolving to 127.0.0.1);
- Origin check: stops other websites in your browser from sending state-changing requests.
This is NOT authentication. Do not expose the server to a network you do not fully trust.
"""

from __future__ import annotations

import os
from urllib.parse import urlparse

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
DEFAULT_HOSTS = "localhost,127.0.0.1,::1,testserver"


def allowed_hosts() -> set[str]:
    raw = os.environ.get("ROBOKO_ALLOWED_HOSTS") or DEFAULT_HOSTS
    return {h.strip().lower() for h in raw.split(",") if h.strip()}


def _hostname(value: str) -> str:
    return (urlparse(f"//{value}").hostname or "").lower()


def protect(app: FastAPI) -> None:
    @app.middleware("http")
    async def guard(request: Request, call_next):
        host = request.headers.get("host", "")
        if _hostname(host) not in allowed_hosts():
            return JSONResponse({"detail": "Host not allowed (set ROBOKO_ALLOWED_HOSTS)."}, status_code=403)
        origin = request.headers.get("origin")
        if request.method not in SAFE_METHODS and origin and urlparse(origin).netloc.lower() != host.lower():
            return JSONResponse({"detail": "Cross-origin request refused."}, status_code=403)
        return await call_next(request)
