"""Security helpers: secret redaction for logs and stored errors, response headers, a body-size limit."""

from __future__ import annotations

import logging
import os
import re

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from .config import get_settings

REDACTED = "[redacted]"

# Shapes of credentials that can turn up in provider replies, exception text or URLs, with replacements.
_PATTERNS = [
    (re.compile(r"\bsk-[A-Za-z0-9_\-]{16,}"), REDACTED),  # OpenAI, DeepSeek and Anthropic style keys
    (re.compile(r"\bAIza[0-9A-Za-z_\-]{30,}"), REDACTED),  # Google API keys
    (re.compile(r"(?i)(bearer\s+)[A-Za-z0-9._\-]{12,}"), r"\1" + REDACTED),
    (re.compile(r"(?i)((?:x-api-key|api[_-]?key|access_token|token)[\"']?\s*[:=]\s*[\"']?)[^\s\"'&,}]{8,}"),
     r"\1" + REDACTED),
    (re.compile(r"(?i)(postgres(?:ql)?(?:\+\w+)?://[^:/\s]+:)[^@\s]+@"), r"\1" + REDACTED + "@"),
]


def _configured_secrets() -> list[str]:
    s = get_settings()
    vals = [s.anthropic_api_key, s.openai_api_key, s.deepseek_api_key, os.environ.get("GEMINI_API_KEY")]
    return [v for v in vals if v and len(v) >= 8]


def redact(text: str | None) -> str | None:
    """Remove API keys, bearer tokens and database passwords from text."""
    if not text:
        return text
    out = str(text)
    for secret in _configured_secrets():
        out = out.replace(secret, REDACTED)
    for pat, repl in _PATTERNS:
        out = pat.sub(repl, out)
    return out


class RedactingFilter(logging.Filter):
    """Redacts every log record before it is written, including its arguments."""

    def filter(self, record: logging.LogRecord) -> bool:
        # Redact the template and each argument separately, keeping the arguments' shape: some
        # formatters (uvicorn's access log) unpack record.args themselves.
        if isinstance(record.msg, str):
            record.msg = redact(record.msg)
        if isinstance(record.args, tuple):
            record.args = tuple(redact(a) if isinstance(a, str) else a for a in record.args)
        elif isinstance(record.args, dict):
            record.args = {k: redact(v) if isinstance(v, str) else v for k, v in record.args.items()}
        if record.exc_info and record.exc_info[1] is not None and not record.exc_text:
            record.exc_text = redact(logging.Formatter().formatException(record.exc_info))
            record.exc_info = None
        return True


def install_log_redaction() -> None:
    f = RedactingFilter()
    for handler in logging.getLogger().handlers:
        handler.addFilter(f)
    for name in ("uvicorn", "uvicorn.error", "uvicorn.access", "httpx", "yardstick"):
        logging.getLogger(name).addFilter(f)


# Interactive API docs load their scripts from a CDN, so they get a looser policy.
_DOCS = ("/docs", "/redoc", "/openapi.json")
HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
    "Cross-Origin-Resource-Policy": "same-site",
}
API_CSP = "default-src 'none'; frame-ancestors 'none'"

MAX_BODY_BYTES = 5_000_000  # dataset uploads are capped at 2 MB; nothing legitimate is bigger


class SecurityMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next) -> Response:
        length = request.headers.get("content-length")
        if length is not None:
            try:
                too_big = int(length) > MAX_BODY_BYTES
            except ValueError:
                return JSONResponse({"detail": "Invalid Content-Length."}, status_code=400)
            if too_big:
                return JSONResponse({"detail": "Request body too large (5 MB limit)."}, status_code=413)
        response = await call_next(request)
        for k, v in HEADERS.items():
            response.headers.setdefault(k, v)
        if not request.url.path.startswith(_DOCS):
            response.headers.setdefault("Content-Security-Policy", API_CSP)
        return response
