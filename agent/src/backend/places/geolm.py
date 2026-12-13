"""Optional, process-resident GeoLM adapters for toponym recognition and ranking.

GeoLM's published linking experiments use a custom spatial BERT encoder and
neighbor-aware geographic pseudo-sentences. This adapter uses the public HF
base checkpoint as a text encoder for an adapted ranker; it does not reproduce
those spatial experiments or inherit their reported metrics.
"""

from __future__ import annotations

import asyncio
import logging
import math
import re
from collections.abc import Sequence
from functools import cache
from threading import Lock
from typing import Any

from pydantic import BaseModel, ConfigDict, Field
from utils.settings import get_settings

from backend.places._models import (
    Place,
    PlaceCandidate,
    PlaceLinkContext,
    PlaceMention,
    PlaceResolution,
)

_logger = logging.getLogger(__name__)
_LINKER_MAX_TOKENS = 256


class RecognizedToponym(BaseModel):
    """A recognized place-name span in the source text."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    name: str = Field(min_length=1)
    start: int = Field(ge=0)
    end: int = Field(gt=0)


_COUNTRY_NAMES = {
    "australia": "AU",
    "canada": "CA",
    "china": "CN",
    "france": "FR",
    "germany": "DE",
    "italy": "IT",
    "japan": "JP",
    "singapore": "SG",
    "south korea": "KR",
    "spain": "ES",
    "thailand": "TH",
    "united kingdom": "GB",
    "united states": "US",
}
_COUNTRY_PATTERN = re.compile(r"(?<!\w)(?:" + "|".join(map(re.escape, _COUNTRY_NAMES)) + r")(?!\w)")


def country_codes_in_text(text: str) -> tuple[str, ...]:
    """Find exact country names locally, including when GeoLM is warming up."""
    return tuple(
        dict.fromkeys(_COUNTRY_NAMES[name] for name in _COUNTRY_PATTERN.findall(text.casefold()))
    )


def country_code_for_name(name: str) -> str | None:
    """Return ISO codes for supported common English country-name mentions."""
    return _COUNTRY_NAMES.get(name.casefold())


_recognition_load_lock = Lock()
_linking_load_lock = Lock()


def _load_recognition_pipeline() -> Any:
    """Load once even when several requests arrive during cold startup."""
    with _recognition_load_lock:
        return _cached_recognition_pipeline()


@cache
def _cached_recognition_pipeline() -> Any:
    """Load the optional English GeoLM token classifier on first use."""
    from transformers import pipeline

    return pipeline(
        "token-classification",
        model=get_settings().geolm_recognition_model,
        aggregation_strategy="simple",
        device=-1,
    )


def _load_linking_encoder() -> tuple[Any, Any]:
    """Load once even when several requests arrive during cold startup."""
    with _linking_load_lock:
        return _cached_linking_encoder()


@cache
def _cached_linking_encoder() -> tuple[Any, Any]:
    """Load the optional text encoder used by the adapted candidate ranker."""
    from transformers import AutoModel, AutoTokenizer

    model_name = get_settings().geolm_linking_model
    tokenizer = AutoTokenizer.from_pretrained(model_name)
    model = AutoModel.from_pretrained(model_name)
    model.eval()
    return tokenizer, model


async def recognize_toponyms(text: str) -> tuple[RecognizedToponym, ...]:
    """Recognize English toponyms without blocking the async event loop."""
    if not get_settings().geolm_enabled or not text.strip():
        return ()
    try:
        async with asyncio.timeout(1.25):
            return await asyncio.to_thread(_recognize_toponyms, text[:16_000])
    except TimeoutError:
        _logger.debug("GeoLM recognition exceeded its time budget")
        return ()
    except (ImportError, OSError, RuntimeError, ValueError) as exc:
        _logger.warning("GeoLM recognition unavailable (%s)", type(exc).__name__)
        return ()


def _recognize_toponyms(text: str) -> tuple[RecognizedToponym, ...]:
    predictions = _load_recognition_pipeline()(text)
    found: dict[tuple[int, int], RecognizedToponym] = {}
    for prediction in predictions:
        start, end = prediction.get("start"), prediction.get("end")
        label = str(prediction.get("entity_group", prediction.get("entity", "")))
        if (
            label.upper().endswith("TOPO")
            and isinstance(start, int)
            and isinstance(end, int)
            and 0 <= start < end <= len(text)
        ):
            name = text[start:end].strip()
        else:
            continue
        if name:
            found[(start, end)] = RecognizedToponym(name=name, start=start, end=end)
    return tuple(found[key] for key in sorted(found))


async def rank_candidates(
    context: PlaceLinkContext,
    mention: PlaceMention,
    candidates: Sequence[Place | PlaceCandidate],
) -> PlaceResolution:
    """Return a single candidate only above the configured absolute similarity floor."""
    if not get_settings().geolm_enabled or not candidates:
        return PlaceResolution()
    try:
        async with asyncio.timeout(2):
            scored = await asyncio.to_thread(_score_candidates, context, mention, candidates)
    except TimeoutError:
        _logger.debug("GeoLM candidate ranking exceeded its time budget")
        return PlaceResolution()
    except (ImportError, OSError, RuntimeError, ValueError) as exc:
        _logger.warning("GeoLM candidate ranking unavailable (%s)", type(exc).__name__)
        return PlaceResolution()
    if len(scored) != len(candidates) or any(not math.isfinite(score) for score in scored):
        return PlaceResolution()
    index, score = max(enumerate(scored), key=lambda item: item[1])
    if score < get_settings().geolm_min_similarity:
        return PlaceResolution()
    if len(scored) > 1:
        runner_up = sorted(scored, reverse=True)[1]
        if score - runner_up < 0.04:
            return PlaceResolution()
    return PlaceResolution(candidates=(candidates[index],))


def _score_candidates(
    context: PlaceLinkContext,
    mention: PlaceMention,
    candidates: Sequence[Place | PlaceCandidate],
) -> list[float]:
    """Compare mention context with name/region/country candidate descriptions."""
    import torch
    from torch.nn import functional

    tokenizer, model = _load_linking_encoder()
    query = _linker_query(tokenizer, context, mention.name)
    if query is None:
        return []
    descriptions = [
        ", ".join(
            value
            for value in (
                candidate.name,
                candidate.parent_region,
                candidate.country_code,
                *(candidate.aliases if isinstance(candidate, PlaceCandidate) else ()),
            )
            if value
        )
        for candidate in candidates
    ]
    encoded = tokenizer(
        [query, *descriptions],
        padding=True,
        truncation=True,
        max_length=_LINKER_MAX_TOKENS,
        return_offsets_mapping=True,
        return_tensors="pt",
    )
    offsets = encoded.pop("offset_mapping").tolist()
    with torch.inference_mode():
        output = model(**encoded)
        hidden = output.last_hidden_state
        query_span = _token_span(offsets[0], query, mention.name)
        if query_span is None:
            return []
        query_embedding = hidden[0, query_span[0] : query_span[1]].mean(dim=0, keepdim=True)
        similarities = []
        for index, candidate in enumerate(candidates, start=1):
            span = _token_span(offsets[index], descriptions[index - 1], candidate.name)
            if span is None:
                return []
            candidate_embedding = hidden[index, span[0] : span[1]].mean(dim=0, keepdim=True)
            similarities.append(
                functional.cosine_similarity(query_embedding, candidate_embedding, dim=-1)[0]
            )
    return [float(value) for value in similarities]


def _linker_query(tokenizer: Any, context: PlaceLinkContext, name: str) -> str | None:
    """Fit the current mention and as many recent messages as the encoder can take."""
    budget = _LINKER_MAX_TOKENS - tokenizer.num_special_tokens_to_add(pair=False)
    current = context.current[:16_000]
    offsets = tokenizer(current, add_special_tokens=False, return_offsets_mapping=True)[
        "offset_mapping"
    ]
    span = _token_span(offsets, current, name)
    if span is None or span[1] - span[0] > budget:
        return None
    if len(offsets) > budget:
        start, end = span
        spare = budget - (end - start)
        first = min(max(0, start - spare // 2), len(offsets) - budget)
        current = current[offsets[first][0] : offsets[first + budget - 1][1]]
    for message in context.previous:
        if len(message) > 16_000:
            break
        expanded = f"{current}\n\n{message}"
        if len(tokenizer(expanded, add_special_tokens=False)["input_ids"]) > budget:
            break
        current = expanded
    return current


def _token_span(offsets: Sequence[Sequence[int]], text: str, phrase: str) -> tuple[int, int] | None:
    """Find token bounds overlapping a phrase, excluding special tokens."""
    match = re.search(re.escape(phrase), text, re.IGNORECASE)
    if match is None:
        return None
    start, end = match.span()
    indices = [
        index
        for index, (token_start, token_end) in enumerate(offsets)
        if token_start < end and token_end > start
    ]
    return (indices[0], indices[-1] + 1) if indices else None
