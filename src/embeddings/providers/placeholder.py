"""
Stands in for options 4-5 until they're specified. It's listed in the
menu (so the user can see the slot exists) but raises a clear error if
actually selected, rather than silently doing nothing or crashing with
an unrelated traceback.
"""

from __future__ import annotations

from src.embeddings.base import EmbeddingProvider


class PlaceholderEmbeddingProvider(EmbeddingProvider):
    def __init__(self, number: int) -> None:
        self.id = f"option{number}"
        self.label = f"Option {number} — not yet specified"

    def embed(self, texts: list[str]) -> list[list[float]]:
        raise NotImplementedError(
            f"{self.label} has no implementation yet. Say which "
            "embedding service/library this option should use, and "
            "it'll be added the same way as 'openai' and 'langchain' "
            "(a new file in src/embeddings/providers/, registered in "
            "src/embeddings/registry.py)."
        )
