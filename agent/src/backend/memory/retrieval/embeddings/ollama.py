"""Text embeddings shared by background publication and interactive recall."""

from collections.abc import Sequence
from urllib.parse import urlsplit, urlunsplit

import httpx
from pydantic import BaseModel
from utils.settings import AppSettings

from backend.memory.retrieval.embeddings.protocol import EmbeddingModelProtocol


class _EmbeddingResponse(BaseModel):
    embeddings: list[list[float]]


class OllamaEmbeddingModel(EmbeddingModelProtocol):
    """Generate embeddings using the configured Ollama host and vector space."""

    def __init__(self, settings: AppSettings) -> None:
        self.settings = settings
        base = urlsplit(settings.openai_base_url)
        path = base.path.rstrip("/").removesuffix("/v1")
        self.url = urlunsplit(base._replace(path=path + "/api/embed", query="", fragment=""))

    async def embed_point(self, text: str) -> Sequence[float]:
        return await self._embed(text)

    async def embed_query(self, text: str) -> Sequence[float]:
        return await self._embed(text)

    async def _embed(self, text: str) -> list[float]:
        async with httpx.AsyncClient(timeout=12) as client:
            response = await client.post(
                self.url,
                json={
                    "model": self.settings.retrieval_embedding_model,
                    "input": text,
                    "dimensions": self.settings.retrieval_embedding_num_dimensions,
                },
            )
            response.raise_for_status()
        vectors = _EmbeddingResponse.model_validate(response.json()).embeddings
        if len(vectors) != 1 or len(vectors[0]) != self.settings.retrieval_embedding_num_dimensions:
            raise ValueError("Ollama returned an unexpected embedding shape")
        return vectors[0]
