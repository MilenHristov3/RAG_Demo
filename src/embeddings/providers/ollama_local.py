"""
Option 3: a local embedding model served by Ollama. No API key, nothing
leaves your machine. Default model: bge-m3 (1024-dimensional vectors,
multilingual, long context).

Before the first run, pull the model once:
    ollama pull bge-m3

Optional in .env (defaults shown):
    OLLAMA_BASE_URL=http://localhost:11434
    OLLAMA_EMBEDDING_MODEL=bge-m3

Use an *embedding* model here (bge-m3, nomic-embed-text, ...), not a
chat model such as mistral: Ollama will return a vector from a chat
model too, but it isn't trained for similarity search, so retrieval
would be poor. Chat models are for writing answers (roadmap step 10).

Talks to Ollama's HTTP API with `requests` (already in
requirements.txt) — no extra package needed.
"""

from __future__ import annotations

import os

from dotenv import load_dotenv

from src.embeddings.base import EmbeddingProvider

DEFAULT_BASE_URL = "http://localhost:11434"
DEFAULT_MODEL = "bge-m3"

# Embedding a batch of long legal chunks on a CPU can take a while;
# don't give up after the usual 30 s.
REQUEST_TIMEOUT_SECONDS = 600


class OllamaEmbeddingProvider(EmbeddingProvider):
    id = "ollama"
    label = "Ollama (local embedding model, no API key; default bge-m3)"

    def __init__(self) -> None:
        load_dotenv()

        try:
            import requests
        except ImportError as exc:
            raise RuntimeError(
                "The 'requests' package is required for this provider. "
                "Install it with: pip install requests"
            ) from exc

        self._requests = requests
        self.base_url = (os.getenv("OLLAMA_BASE_URL") or DEFAULT_BASE_URL).rstrip("/")
        self.model = os.getenv("OLLAMA_EMBEDDING_MODEL") or DEFAULT_MODEL

        self._check_server_and_model()

    # --------------------------------------------------------------
    # Setup checks: fail here, with a clear message, rather than in
    # the middle of a batch.
    # --------------------------------------------------------------

    def _check_server_and_model(self) -> None:
        try:
            response = self._requests.get(f"{self.base_url}/api/tags", timeout=10)
            response.raise_for_status()
        except self._requests.RequestException as exc:
            raise RuntimeError(
                f"Cannot reach Ollama at {self.base_url} ({exc.__class__.__name__}). "
                "Start Ollama (open the Ollama app, or run `ollama serve`), or "
                "set OLLAMA_BASE_URL in .env if it runs elsewhere."
            ) from exc

        installed = {
            model.get("name", "")
            for model in response.json().get("models", [])
        }

        if not _is_installed(self.model, installed):
            available = ", ".join(sorted(installed)) or "none"
            raise RuntimeError(
                f"Ollama model '{self.model}' is not installed. Run: "
                f"ollama pull {self.model}   (installed models: {available})"
            )

    # --------------------------------------------------------------
    # Embedding
    # --------------------------------------------------------------

    def embed(self, texts: list[str]) -> list[list[float]]:
        response = self._requests.post(
            f"{self.base_url}/api/embed",
            json={"model": self.model, "input": texts},
            timeout=REQUEST_TIMEOUT_SECONDS,
        )

        if response.status_code == 404 and "model" not in response.text.lower():
            # Ollama older than the batch /api/embed endpoint.
            return [self._embed_legacy(text) for text in texts]

        if response.status_code != 200:
            raise RuntimeError(
                f"Ollama returned HTTP {response.status_code} for model "
                f"'{self.model}': {response.text[:300]}"
            )

        vectors = response.json().get("embeddings") or []

        if len(vectors) != len(texts):
            raise RuntimeError(
                f"Ollama returned {len(vectors)} embeddings for {len(texts)} texts."
            )

        return vectors

    def _embed_legacy(self, text: str) -> list[float]:
        response = self._requests.post(
            f"{self.base_url}/api/embeddings",
            json={"model": self.model, "prompt": text},
            timeout=REQUEST_TIMEOUT_SECONDS,
        )

        if response.status_code != 200:
            raise RuntimeError(
                f"Ollama returned HTTP {response.status_code}: {response.text[:300]}"
            )

        return response.json()["embedding"]


def _is_installed(model: str, installed: set[str]) -> bool:
    """`ollama pull bge-m3` lists itself as 'bge-m3:latest'; accept the
    name with or without a tag."""

    if model in installed:
        return True

    if ":" not in model:
        return f"{model}:latest" in installed

    return False
