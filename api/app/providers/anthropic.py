"""Anthropic Messages API over plain HTTP."""

from __future__ import annotations

import time

import httpx

from .base import Completion, CompletionRequest, ModelInfo, ProviderError, classify_http_error

API = "https://api.anthropic.com/v1"
VERSION = "2023-06-01"


class AnthropicProvider:
    key = "anthropic"
    is_local = False

    def __init__(self, api_key: str | None):
        self.api_key = api_key

    def _headers(self) -> dict:
        if not self.api_key:
            raise ProviderError("api_error", "ANTHROPIC_API_KEY is not set")
        return {"x-api-key": self.api_key, "anthropic-version": VERSION, "content-type": "application/json"}

    async def complete(self, req: CompletionRequest) -> Completion:
        body: dict = {
            "model": req.model,
            "max_tokens": req.max_tokens,
            "messages": [{"role": "user", "content": req.user_prompt}],
            "temperature": req.temperature,
        }
        if req.system_prompt:
            body["system"] = req.system_prompt
        if req.top_p is not None:
            body["top_p"] = req.top_p
        start = time.perf_counter()
        try:
            async with httpx.AsyncClient(timeout=req.timeout_s) as client:
                r = await client.post(f"{API}/messages", json=body, headers=self._headers())
        except httpx.TimeoutException as e:
            raise ProviderError("timeout", f"anthropic timed out after {req.timeout_s}s") from e
        except httpx.HTTPError as e:
            raise ProviderError("api_error", f"anthropic unreachable: {e}", retryable=True) from e
        latency = (time.perf_counter() - start) * 1000
        if r.status_code != 200:
            raise classify_http_error(r.status_code, r.text)
        data = r.json()
        text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
        usage = data.get("usage") or {}
        return Completion(
            text=text,
            input_tokens=int(usage.get("input_tokens") or 0),
            output_tokens=int(usage.get("output_tokens") or 0),
            cached_input_tokens=int(usage.get("cache_read_input_tokens") or 0),
            latency_ms=latency,
            model=data.get("model") or req.model,
            raw={"stop_reason": data.get("stop_reason")},
        )

    async def list_models(self) -> list[ModelInfo]:
        async with httpx.AsyncClient(timeout=10) as client:
            r = await client.get(f"{API}/models", headers=self._headers(), params={"limit": 100})
        if r.status_code != 200:
            raise classify_http_error(r.status_code, r.text)
        return [
            ModelInfo(model_id=m["id"], display_name=m.get("display_name") or m["id"])
            for m in r.json().get("data", [])
        ]

    async def health(self) -> tuple[bool, str]:
        if not self.api_key:
            return False, "ANTHROPIC_API_KEY is not set"
        try:
            models = await self.list_models()
            return True, f"{len(models)} models available"
        except Exception as e:  # noqa: BLE001
            return False, str(e)[:300]
