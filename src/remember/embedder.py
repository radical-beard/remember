"""Embedding client — calls Ollama directly (on mac-mini) or the HTTP API (remote)."""

from __future__ import annotations

import os

import requests

from .config import (
    EMBEDDING_BATCH_SIZE,
    EMBEDDING_MODEL,
    OLLAMA_BASE_URL,
    REMEMBER_API_URL,
)

# When running ON the mac-mini (indexer, api_server), use Ollama directly.
# When running remotely (laptop CLI, MCP), use the HTTP API.
_USE_API = os.environ.get("REMEMBER_USE_API", "").lower() not in ("0", "false", "no", "")


def _embed_via_ollama(
    texts: list[str], model: str, batch_size: int,
) -> list[list[float]]:
    url = f"{OLLAMA_BASE_URL}/api/embed"
    all_embeddings: list[list[float]] = []

    for i in range(0, len(texts), batch_size):
        batch = texts[i : i + batch_size]
        response = requests.post(
            url, json={"model": model, "input": batch}, timeout=120,
        )
        response.raise_for_status()
        data = response.json()
        embeddings = data.get("embeddings", [])
        if len(embeddings) != len(batch):
            raise RuntimeError(
                f"Expected {len(batch)} embeddings, got {len(embeddings)}"
            )
        # Ollama may return int 0 instead of float 0.0 for some dimensions.
        # psycopg3 cannot serialize lists of mixed types, so coerce to float.
        all_embeddings.extend([float(v) for v in emb] for emb in embeddings)

    return all_embeddings


def _embed_via_api(
    texts: list[str], model: str, batch_size: int,
) -> list[list[float]]:
    url = f"{REMEMBER_API_URL}/embed"
    all_embeddings: list[list[float]] = []

    for i in range(0, len(texts), batch_size):
        batch = texts[i : i + batch_size]
        response = requests.post(
            url, json={"input": batch, "model": model}, timeout=120,
        )
        response.raise_for_status()
        data = response.json()
        all_embeddings.extend(data["embeddings"])

    return all_embeddings


def embed_texts(
    texts: list[str],
    model: str = EMBEDDING_MODEL,
    batch_size: int = EMBEDDING_BATCH_SIZE,
) -> list[list[float]]:
    """Embed a list of texts. Uses HTTP API if REMEMBER_USE_API is set, else Ollama directly."""
    if _USE_API:
        return _embed_via_api(texts, model, batch_size)
    return _embed_via_ollama(texts, model, batch_size)
