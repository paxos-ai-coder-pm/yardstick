import logging

from app.providers.base import ProviderError, classify_http_error
from app.security import REDACTED, RedactingFilter, redact


def test_redact_removes_keys_tokens_and_passwords():
    text = ("key sk-abcdefghijklmnopqrstuvwx failed; Authorization: Bearer abcdef1234567890xyz; "
            "url postgresql+psycopg://yardstick:hunter2secret@db:5432/x; api_key=AIzaSyA1234567890abcdefghijklmnopqrstu")
    out = redact(text)
    for secret in ("sk-abcdefghijklmnopqrstuvwx", "abcdef1234567890xyz", "hunter2secret", "AIzaSyA1234567890"):
        assert secret not in out
    assert out.count(REDACTED) >= 4
    assert "postgresql+psycopg://yardstick:" in out and "@db:5432/x" in out
    # Ordinary text, token counts included, is left alone.
    assert redact("max_tokens: 4000, 12 tokens used") == "max_tokens: 4000, 12 tokens used"


def test_configured_key_is_redacted_even_without_a_known_shape(monkeypatch):
    from app.config import get_settings

    monkeypatch.setenv("DEEPSEEK_API_KEY", "plainsecretvalue123")
    get_settings.cache_clear()
    try:
        assert "plainsecretvalue123" not in redact("echo: plainsecretvalue123")
    finally:
        monkeypatch.setenv("DEEPSEEK_API_KEY", "")
        get_settings.cache_clear()


def test_provider_errors_are_stored_redacted():
    err = classify_http_error(401, '{"error": "invalid key sk-livekey000000000000000000"}')
    assert "sk-livekey" not in str(err)
    assert "sk-livekey" not in str(ProviderError("api_error", "Bearer sk-livekey000000000000000000"))


def test_log_records_are_redacted():
    rec = logging.LogRecord("yardstick", logging.INFO, __file__, 1, "calling with %s", ("sk-zzzzzzzzzzzzzzzzzzzzzz",), None)
    RedactingFilter().filter(rec)
    assert "sk-zzzz" not in rec.getMessage()


def test_security_headers_and_body_limit(client):
    r = client.get("/api/health")
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["x-frame-options"] == "DENY"
    assert "default-src 'none'" in r.headers["content-security-policy"]
    # The interactive docs need their CDN scripts, so they don't get the strict policy.
    assert "content-security-policy" not in client.get("/docs").headers
    big = client.post("/api/datasets/upload", content=b"x", headers={"content-length": str(6_000_000)})
    assert big.status_code == 413


def test_cors_allows_only_the_configured_origin(client):
    ok = client.options("/api/experiments", headers={"Origin": "http://localhost:3000",
                                                     "Access-Control-Request-Method": "POST"})
    assert ok.headers.get("access-control-allow-origin") == "http://localhost:3000"
    bad = client.options("/api/experiments", headers={"Origin": "http://evil.example",
                                                      "Access-Control-Request-Method": "POST"})
    assert "access-control-allow-origin" not in bad.headers


def test_access_log_arguments_keep_their_shape():
    """uvicorn's access formatter unpacks record.args, so redaction must keep them a 5-tuple."""
    import uvicorn.logging

    rec = logging.LogRecord("uvicorn.access", logging.INFO, __file__, 1, '%s - "%s %s HTTP/%s" %d',
                            ("1.2.3.4:5", "GET", "/x?api_key=sk-zzzzzzzzzzzzzzzzzzzzzz", "1.1", 200), None)
    RedactingFilter().filter(rec)
    line = uvicorn.logging.AccessFormatter("%(client_addr)s %(request_line)s %(status_code)s").format(rec)
    assert "sk-zzzz" not in line and "GET /x?api_key=" in line and "200" in line
