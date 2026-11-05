"""
Option 2: the same OpenAI Embeddings API, called through LangChain
instead of directly. Kept as a separate provider (not just a flag on
Option 1) because that's genuinely a different code path and a
different package dependency — this is what lets a document go
through LangChain's embedding interface, loaders, text splitters, etc.
later if the project grows into using more of LangChain.

Required in .env:
    LANGCHAIN_OPENAI_API_KEY   (falls back to OPENAI_API_KEY if unset,
                                 so you don't have to duplicate the key
                                 if you're only ever using one OpenAI
                                 account for both providers)

Optional in .env:
    LANGCHAIN_EMBEDDING_MODEL   (default: text-embedding-3-small)
"""

from __future__ import annotations

import os

from dotenv import load_dotenv

from src.embeddings.base import EmbeddingProvider

DEFAULT_MODEL = "text-embedding-3-small"


class LangChainEmbeddingProvider(EmbeddingProvider):
    id = "langchain"
    label = "LangChain (OpenAI embeddings, via LangChain)"

    def __init__(self) -> None:
        load_dotenv()

        self.api_key = os.getenv("LANGCHAIN_OPENAI_API_KEY") or os.getenv(
            "OPENAI_API_KEY"
        )
        self.model = os.getenv("LANGCHAIN_EMBEDDING_MODEL", DEFAULT_MODEL)

        if not self.api_key:
            raise RuntimeError(
                "LANGCHAIN_OPENAI_API_KEY (or OPENAI_API_KEY) is not set. "
                "Add one to your .env file (copy .env.example to .env "
                "and fill it in)."
            )

        try:
            from langchain_openai import OpenAIEmbeddings
        except ImportError as exc:
            raise RuntimeError(
                "The 'langchain-openai' package is required for this "
                "provider. Install it with: "
                "pip install langchain langchain-openai"
            ) from exc

        self._client = OpenAIEmbeddings(
            model=self.model,
            api_key=self.api_key,
        )

    def embed(self, texts: list[str]) -> list[list[float]]:
        return self._client.embed_documents(texts)
