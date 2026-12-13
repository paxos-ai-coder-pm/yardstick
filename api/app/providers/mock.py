"""A scripted provider for tests. Never used for live or demo results."""

from __future__ import annotations

from collections.abc import Callable

from .base import Completion, CompletionRequest, ModelInfo


class MockProvider:
    key = "mock"
    is_local = True

    def __init__(self, responder: Callable[[CompletionRequest], str] | None = None):
        self.responder = responder or (lambda req: "FINAL ANSWER: 42")
        self.calls: list[CompletionRequest] = []

    async def complete(self, req: CompletionRequest) -> Completion:
        self.calls.append(req)
        text = self.responder(req)
        return Completion(
            text=text,
            input_tokens=max(1, len(req.user_prompt) // 4),
            output_tokens=max(1, len(text) // 4),
            latency_ms=5.0,
            model=req.model,
        )

    async def list_models(self) -> list[ModelInfo]:
        return [ModelInfo(model_id="mock-model", display_name="Mock model")]

    async def health(self) -> tuple[bool, str]:
        return True, "mock"
