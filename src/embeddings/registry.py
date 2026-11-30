"""
The list of embedding providers offered to the user, in the order
they're displayed. Each entry is a lightweight spec, not the provider
itself — the actual class (and its imports: openai, langchain-openai,
...) is only loaded when that provider is selected, via `factory()`.
This means picking "LangChain" doesn't require the `openai` package to
be installed, and vice versa, and an unimplemented placeholder option
doesn't need any package at all.

To add a real implementation for option 4/5 later: write a new class
in providers/ (copy providers/openai_direct.py as a template), then
replace that option's `factory` below with one that imports and
returns it — nothing else in this file, embedder.py, or the CLI needs
to change.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, TYPE_CHECKING

if TYPE_CHECKING:
    from src.embeddings.base import EmbeddingProvider


@dataclass
class ProviderSpec:
    id: str
    label: str
    factory: Callable[[], "EmbeddingProvider"]
    implemented: bool = True


def _load_openai() -> "EmbeddingProvider":
    from src.embeddings.providers.openai_direct import OpenAIEmbeddingProvider

    return OpenAIEmbeddingProvider()


def _load_langchain() -> "EmbeddingProvider":
    from src.embeddings.providers.langchain_openai import LangChainEmbeddingProvider

    return LangChainEmbeddingProvider()


def _load_ollama() -> "EmbeddingProvider":
    from src.embeddings.providers.ollama_local import OllamaEmbeddingProvider

    return OllamaEmbeddingProvider()


def _load_placeholder(number: int) -> Callable[[], "EmbeddingProvider"]:
    def factory() -> "EmbeddingProvider":
        from src.embeddings.providers.placeholder import PlaceholderEmbeddingProvider

        return PlaceholderEmbeddingProvider(number)

    return factory


PROVIDERS: list[ProviderSpec] = [
    ProviderSpec(
        id="openai",
        label="OpenAI Embeddings API (direct)",
        factory=_load_openai,
    ),
    ProviderSpec(
        id="langchain",
        label="LangChain (OpenAI embeddings, via LangChain)",
        factory=_load_langchain,
    ),
    ProviderSpec(
        id="ollama",
        label="Ollama (local embedding model, no API key; default bge-m3)",
        factory=_load_ollama,
    ),
    ProviderSpec(
        id="option4",
        label="Option 4 — not yet specified",
        factory=_load_placeholder(4),
        implemented=False,
    ),
    ProviderSpec(
        id="option5",
        label="Option 5 — not yet specified",
        factory=_load_placeholder(5),
        implemented=False,
    ),
]


def get_provider_spec(provider_id: str) -> ProviderSpec:
    for spec in PROVIDERS:
        if spec.id == provider_id:
            return spec

    known = ", ".join(p.id for p in PROVIDERS)
    raise ValueError(f"Unknown provider '{provider_id}'. Known providers: {known}")
