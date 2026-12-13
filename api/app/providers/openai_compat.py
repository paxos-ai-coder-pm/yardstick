"""OpenAI-compatible chat completions. Used for LM Studio, OpenAI and any
other server that speaks the same API."""

from __future__ import annotations

import time

import httpx

from .base import Completion, CompletionRequest, ModelInfo, ProviderError, classify_http_error


class OpenAICompatibleProvider:
    def __init__(self, key: str, base_url: str, api_key: str | None = None, is_local: bool = False):
        self.key = key
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.is_local = is_local

    def _headers(self) -> dict:
        h = {"Content-Type": "application/json"}
        if self.api_key:
            h["Authorization"] = f"Bearer {self.api_key}"
        return h

    async def complete(self, req: CompletionRequest) -> Completion:
        messages = []
        if req.system_prompt:
            messages.append({"role": "system", "content": req.system_prompt})
        messages.append({"role": "user", "content": req.user_prompt})
        body: dict = {
            "model": req.model,
            "messages": messages,
            "temperature": req.temperature,
            "max_tokens": req.max_tokens,
            "stream": False,
        }
        if req.top_p is not None:
            body["top_p"] = req.top_p
        if req.reasoning_effort:
            body["reasoning_effort"] = req.reasoning_effort

        start = time.perf_counter()
        try:
            async with httpx.AsyncClient(timeout=req.timeout_s) as client:
                r = await client.post(f"{self.base_url}/chat/completions", json=body, headers=self._headers())
        except httpx.TimeoutException as e:
            raise ProviderError("timeout", f"{self.key} timed out after {req.timeout_s}s") from e
        except httpx.HTTPError as e:
            raise ProviderError("api_error", f"{self.key} unreachable: {e}", retryable=True) from e
        latency = (time.perf_counter() - start) * 1000
        if r.status_code != 200:
            raise classify_http_error(r.status_code, r.text)

        data = r.json()
        choice = (data.get("choices") or [{}])[0]
        msg = choice.get("message") or {}
        text = msg.get("content") or ""
        usage = data.get("usage") or {}
        details = usage.get("completion_tokens_details") or {}
        prompt_details = usage.get("prompt_tokens_details") or {}
        return Completion(
            text=text,
            input_tokens=int(usage.get("prompt_tokens") or 0),
            output_tokens=int(usage.get("completion_tokens") or 0),
            cached_input_tokens=int(prompt_details.get("cached_tokens") or usage.get("prompt_cache_hit_tokens") or 0),
            reasoning_tokens=int(details.get("reasoning_tokens") or 0),
            latency_ms=latency,
            model=data.get("model") or req.model,
            raw={"finish_reason": choice.get("finish_reason")},
        )

    async def embed(self, model: str, texts: list[str], timeout_s: float = 60) -> list[list[float]]:
        try:
            async with httpx.AsyncClient(timeout=timeout_s) as client:
                r = await client.post(
                    f"{self.base_url}/embeddings", json={"model": model, "input": texts}, headers=self._headers()
                )
        except httpx.HTTPError as e:
            raise ProviderError("api_error", f"embedding call failed: {e}") from e
        if r.status_code != 200:
            raise classify_http_error(r.status_code, r.text)
        return [d["embedding"] for d in r.json()["data"]]

    async def list_models(self) -> list[ModelInfo]:
        async with httpx.AsyncClient(timeout=10) as client:
            r = await client.get(f"{self.base_url}/models", headers=self._headers())
        if r.status_code != 200:
            raise classify_http_error(r.status_code, r.text)
        out = []
        for m in r.json().get("data", []):
            mid = m["id"]
            kind = "embedding" if "embed" in mid.lower() else "llm"
            out.append(ModelInfo(model_id=mid, display_name=mid, kind=kind))
        return out

    async def health(self) -> tuple[bool, str]:
        try:
            models = await self.list_models()
            return True, f"{len(models)} models available"
        except Exception as e:  # noqa: BLE001
            return False, str(e)[:300]
