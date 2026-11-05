"""
Option 1: OpenAI's Embeddings API, called directly (no LangChain in
between). Configured entirely through .env — see .env.example.

Required in .env:
    OPENAI_API_KEY

Optional in .env:
    OPENAI_EMBEDDING_MODEL   (default: text-embedding-3-small)
"""

from __future__ import annotations

import os

from dotenv import load_dotenv

from src.embeddings.base import EmbeddingProvider

DEFAULT_MODEL = "text-embedding-3-small"


class OpenAIEmbeddingProvider(EmbeddingProvider):
    id = "openai"
    label = "OpenAI Embeddings API (direct)"

    def __init__(self) -> None:
        load_dotenv()

        self.api_key = os.getenv("OPENAI_API_KEY")
        self.model = os.getenv("OPENAI_EMBEDDING_MODEL", DEFAULT_MODEL)

        if not self.api_key:
            raise RuntimeError(
                "OPENAI_API_KEY is not set. Add it to your .env file "
                "(copy .env.example to .env and fill it in)."
            )

        try:
            import openai
        except ImportError as exc:
            raise RuntimeError(
                "The 'openai' package is required for this provider. "
                "Install it with: pip install openai"
            ) from exc

        self._client = openai.OpenAI(api_key=self.api_key)

    def embed(self, texts: list[str]) -> list[list[float]]:
        response = self._client.embeddings.create(
            model=self.model,
            input=texts,
        )

        return [item.embedding for item in response.data]
