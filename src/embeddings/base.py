"""
Common interface every embedding provider implements, so embedder.py
(and later, the retrieval step) can call any of them the same way
without knowing which service is actually behind it.
"""

from __future__ import annotations

from abc import ABC, abstractmethod


class EmbeddingProvider(ABC):
    """
    A provider turns a batch of chunk texts into vectors.

    Subclasses do their setup (reading .env, creating an API client)
    in __init__, and should raise a clear, actionable RuntimeError
    there if something required is missing (an API key, a package) —
    see providers/openai_direct.py for the expected style. That way
    the error surfaces when the user picks that provider, not as a
    cryptic exception mid-batch.
    """

    id: str
    label: str
    model: str | None = None

    @abstractmethod
    def embed(self, texts: list[str]) -> list[list[float]]:
        """Embed a batch of texts, returning one vector per text, in order."""

    def embed_one(self, text: str) -> list[float]:
        return self.embed([text])[0]
