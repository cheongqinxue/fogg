"""Text extraction and tokenization shared by retrieval adapters."""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any

_TOKEN_RE = re.compile(r"[^\W_]+(?:['’][^\W_]+)*", re.UNICODE)
_EXCLUDED_KEYS = {"url", "uri", "href", "image", "video", "media", "storage_key", "source_url"}


def text_values(value: Any, *, key: str = "") -> list[str]:
    """Collect human-readable strings without treating URLs or media references as prose."""
    if key.casefold() in _EXCLUDED_KEYS:
        return []
    if isinstance(value, str):
        return [value] if value.strip() else []
    if isinstance(value, Mapping):
        return [
            text
            for child_key, child in value.items()
            for text in text_values(child, key=str(child_key))
        ]
    if isinstance(value, (list, tuple)):
        return [text for child in value for text in text_values(child)]
    return []


def payload_text(value: Any) -> str:
    """Flatten textual payload fields for lexical indexing or text-only model inputs."""
    return "\n".join(text.strip() for text in text_values(value))


def tokenize(text: str) -> list[str]:
    """Tokenize case-insensitively while preserving exact word forms (no stemming)."""
    return [token.casefold() for token in _TOKEN_RE.findall(text)]
