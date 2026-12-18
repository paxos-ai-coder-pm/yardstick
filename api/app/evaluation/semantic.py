"""Embedding similarity against the reference answer, using LM Studio's local
nomic embedding model. It is reported as a separate dimension and never decides
pass/fail on its own."""

from __future__ import annotations

import math

from ..agents.runner import extract_final_answer
from ..config import get_settings
from ..providers import ProviderError, get_provider


def cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a))
    nb = math.sqrt(sum(y * y for y in b))
    return dot / (na * nb) if na and nb else 0.0


async def embedding_similarity(output: str, reference: str) -> float | None:
    """Cosine similarity in [0, 1], or None if the embedding model isn't available."""
    provider = get_provider("lmstudio")
    if not hasattr(provider, "embed"):
        return None
    try:
        vecs = await provider.embed(
            get_settings().default_embedding_model,
            [extract_final_answer(output)[:4000], extract_final_answer(reference)[:4000]],
        )
    except (ProviderError, KeyError, IndexError, OSError, ValueError, TypeError):  # ValueError covers bad JSON
        return None
    # Similarity is optional: a short or malformed reply means "no similarity", never a grading error.
    if not isinstance(vecs, (list, tuple)) or len(vecs) < 2:
        return None
    a, b = vecs[0], vecs[1]
    if (not isinstance(a, (list, tuple)) or not isinstance(b, (list, tuple)) or not a or len(a) != len(b)
            or not all(isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) for x in (*a, *b))):
        return None
    return max(0.0, min(1.0, cosine(a, b)))
