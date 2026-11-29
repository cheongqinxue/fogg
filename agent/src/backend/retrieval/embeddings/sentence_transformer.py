"""Lazy async adapter for configurable Sentence Transformers embedding models."""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Mapping, Sequence
from typing import Any
from urllib.parse import urlsplit

from backend.retrieval._models import RetrievalPoint, RetrievalQuery
from backend.retrieval._text import payload_text
from utils.settings import AppSettings, get_settings

ModelFactory = Callable[..., Any]


class SentenceTransformerEmbeddingModel:
    """Generate normalized embeddings without blocking the asyncio event loop.

    The model is loaded on first use and held for this adapter's lifetime. Content payloads may
    contain Sentence Transformers' multimodal fields; URLs and storage-key resolution deliberately
    stay outside this adapter.
    """

    def __init__(
        self,
        settings: AppSettings | None = None,
        *,
        model_factory: ModelFactory | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self._model_factory = model_factory
        self._model: Any | None = None
        self._load_lock = asyncio.Lock()
        self._encode_lock = asyncio.Lock()

    @property
    def model_name(self) -> str:
        return self.settings.retrieval_embedding_model

    @property
    def num_dimensions(self) -> int:
        return self.settings.retrieval_embedding_num_dimensions

    async def embed_point(self, point: RetrievalPoint) -> Sequence[float]:
        return await self._embed(
            point.content,
            prompt_name=self._prompt_name(
                self.settings.retrieval_embedding_document_prompt, "Document"
            ),
        )

    async def embed_query(self, query: RetrievalQuery) -> Sequence[float]:
        return await self._embed(
            query.content,
            prompt_name=self._prompt_name(
                self.settings.retrieval_embedding_query_prompt, "SearchQuery"
            ),
        )

    def _prompt_name(self, configured: str, google_default: str) -> str | None:
        configured = configured.strip()
        if configured.casefold() == "none":
            return None
        if configured:
            return configured
        if self.model_name == "google/embeddinggemma-2":
            return google_default
        return None

    async def _embed(self, content: Mapping[str, Any], *, prompt_name: str | None) -> list[float]:
        payload: Any = dict(content)
        if not any(key in payload for key in ("text", "image", "video", "audio")):
            payload = {"text": payload_text(payload)}
        if "text" in payload and not isinstance(payload["text"], str):
            raise TypeError("Retrieval payload 'text' must be a string")
        _reject_remote_media_references(payload)
        if not payload:
            raise ValueError("Cannot embed an empty retrieval payload")

        async with self._encode_lock:
            model = await self._get_model()
            result = await asyncio.to_thread(
                model.encode,
                [payload],
                normalize_embeddings=True,
                truncate_dim=self.num_dimensions,
                convert_to_numpy=True,
                show_progress_bar=False,
                **({"prompt_name": prompt_name} if prompt_name else {}),
            )
        if hasattr(result, "tolist"):
            result = result.tolist()
        vector = [float(value) for value in result[0]]
        if len(vector) != self.num_dimensions:
            raise ValueError(
                f"Embedding model {self.model_name!r} returned {len(vector)} dimensions; "
                f"configured for {self.num_dimensions}."
            )
        return vector

    async def _get_model(self) -> Any:
        if self._model is not None:
            return self._model
        async with self._load_lock:
            if self._model is None:
                factory = self._model_factory or _load_sentence_transformer
                self._model = await asyncio.to_thread(
                    factory,
                    self.model_name,
                    device="cpu",
                )
        return self._model


def _reject_remote_media_references(payload: Mapping[str, Any]) -> None:
    """Require callers to resolve media to local objects before model preprocessing."""
    for key in ("image", "video", "audio"):
        if key in payload:
            _validate_media_value(payload[key], key=key)


def _validate_media_value(value: Any, *, key: str) -> None:
    if isinstance(value, str):
        if urlsplit(value).scheme.casefold() in {"http", "https", "ftp", "s3", "gs"}:
            raise ValueError(
                f"Resolve remote {key} references before embedding; network fetch is disabled"
            )
        return
    if isinstance(value, Mapping):
        for child_key, child_value in value.items():
            if str(child_key).casefold() in {"url", "uri", "href", "storage_key", "source_url"}:
                raise ValueError(
                    f"Resolve {key} references to local media before embedding; network fetch is disabled"
                )
            _validate_media_value(child_value, key=key)
    elif isinstance(value, (list, tuple)):
        for item in value:
            _validate_media_value(item, key=key)


def _load_sentence_transformer(model_name: str, *, device: str | None) -> Any:
    try:
        from sentence_transformers import SentenceTransformer
    except ImportError as exc:
        raise RuntimeError(
            "Embedding support is not installed. Install FOGG with the 'retrieval' extra."
        ) from exc

    kwargs: dict[str, Any] = {"device": device}
    # This model can omit its unused audio tower for lower memory use. Other models are untouched.
    if model_name == "google/embeddinggemma-2":
        kwargs["config_kwargs"] = {"audio_config": None}
    return SentenceTransformer(model_name, **kwargs)
