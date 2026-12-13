from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol


@dataclass
class CompletionRequest:
    model: str
    user_prompt: str
    system_prompt: str = ""
    temperature: float = 0.2
    max_tokens: int = 512
    top_p: float | None = None
    timeout_s: float = 180.0
    reasoning_effort: str | None = None


@dataclass
class Completion:
    text: str
    input_tokens: int
    output_tokens: int
    latency_ms: float
    model: str
    cached_input_tokens: int = 0
    reasoning_tokens: int = 0
    raw: dict = field(default_factory=dict)


@dataclass
class ModelInfo:
    model_id: str
    display_name: str
    kind: str = "llm"  # llm | embedding
    context_window: int | None = None


class ProviderError(Exception):
    """A failed provider call, already classified into a failure type from the spec."""

    def __init__(self, failure_type: str, message: str, retryable: bool = False):
        # Provider replies can echo request headers; keep keys out of stored errors and logs.
        from ..security import redact

        super().__init__(redact(message))
        self.failure_type = failure_type  # timeout | rate_limit | api_error | context_overflow
        self.retryable = retryable


class Provider(Protocol):
    key: str
    is_local: bool

    async def complete(self, req: CompletionRequest) -> Completion: ...

    async def list_models(self) -> list[ModelInfo]: ...

    async def health(self) -> tuple[bool, str]: ...


def classify_http_error(status: int, body: str) -> ProviderError:
    lowered = body.lower()
    if status == 429:
        return ProviderError("rate_limit", f"HTTP 429: {body[:300]}", retryable=True)
    if "context" in lowered and ("length" in lowered or "window" in lowered or "too long" in lowered):
        return ProviderError("context_overflow", f"HTTP {status}: {body[:300]}")
    if status >= 500 or status == 529:
        return ProviderError("api_error", f"HTTP {status}: {body[:300]}", retryable=True)
    return ProviderError("api_error", f"HTTP {status}: {body[:300]}")
