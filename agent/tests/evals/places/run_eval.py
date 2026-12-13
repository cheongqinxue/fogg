"""Run the opt-in GeoLM versus local LFM place-linking evaluation."""

from __future__ import annotations

import asyncio
import json
import math
import os
from datetime import UTC, datetime
from pathlib import Path

from backend.places import PlaceCandidate, PlaceLinkContext, PlaceMention, geolm
from backend.places.geolm import _linker_query, _score_candidates
from langchain_openai import ChatOpenAI
from pydantic import BaseModel, ConfigDict
from utils.settings import get_settings

EVAL_DIR = Path(__file__).parent
CASES_PATH = EVAL_DIR / "fixtures" / "cases.json"
CANDIDATES_PATH = EVAL_DIR / "fixtures" / "candidates.json"
RESULTS_DIR = EVAL_DIR / "results"
RESULTS_PATH = RESULTS_DIR / "latest.json"


class CandidateChoice(BaseModel):
    """One selected normalized candidate, or an abstention."""

    model_config = ConfigDict(extra="forbid")

    candidate_id: str | None


def _load_inputs() -> tuple[list[dict[str, object]], dict[str, tuple[PlaceCandidate, ...]]]:
    """Load immutable contexts and production-normalized candidate snapshots."""
    cases = json.loads(CASES_PATH.read_text(encoding="utf-8"))["cases"]
    snapshots = json.loads(CANDIDATES_PATH.read_text(encoding="utf-8"))["regions"]
    candidates = {
        row["mention"]: tuple(PlaceCandidate.model_validate(item) for item in row["candidates"])
        for row in snapshots
    }
    return cases, candidates


def _chat_model():
    """Create an explicitly local LFM client; never consult paid-provider settings."""
    return ChatOpenAI(
        model="lfm3:1.7b",
        base_url="http://127.0.0.1:11434/v1",
        api_key="local-eval-only",
        temperature=0,
        max_tokens=160,
        timeout=120,
    ).with_structured_output(CandidateChoice, method="json_schema")


def _llm_prompt(context: str, mention: str, candidates: tuple[PlaceCandidate, ...]) -> str:
    """Build a model prompt only from source context and normalized candidate data."""
    rows = [
        {
            "id": candidate.provider_place_id,
            "name": candidate.name,
            "kind": candidate.kind,
            "parent_region": candidate.parent_region,
            "country_code": candidate.country_code,
        }
        for candidate in candidates
    ]
    return (
        "Resolve the place mentioned in the context using only these candidate records. "
        "Choose the candidate that the context supports. If the context leaves the location "
        "ambiguous, or none of the candidates fits, return candidate_id=null. Do not infer "
        "missing places. Candidate IDs are opaque output keys.\n\n"
        f"Mention: {mention}\nContext: {context}\nCandidates: "
        f"{json.dumps(rows, ensure_ascii=False)}"
    )


def _choice_id(choice: CandidateChoice, candidates: tuple[PlaceCandidate, ...]) -> str | None:
    """Treat malformed/nonmember model IDs as execution errors, not abstentions."""
    selected = choice.candidate_id
    known = {candidate.provider_place_id for candidate in candidates}
    if selected is not None and selected not in known:
        raise ValueError(f"model returned a candidate ID outside the supplied list: {selected}")
    return selected


async def run() -> dict[str, object]:
    """Run every fixed probe through both local rankers and write incremental output."""
    if os.getenv("RUN_MODEL_EVALS") != "1" or os.getenv("GEOLM_ENABLED") != "true":
        raise RuntimeError("Set RUN_MODEL_EVALS=1 and GEOLM_ENABLED=true")
    cases, candidates_by_mention = _load_inputs()
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    llm = _chat_model()
    settings = get_settings()
    rows: list[dict[str, object]] = []
    for index, case in enumerate(cases, start=1):
        mention = str(case["mention"])
        context = str(case["context"])
        candidates = candidates_by_mention[mention]
        target_ids = tuple(str(value) for value in case["target_ids"])
        target_present = bool(
            set(target_ids) & {candidate.provider_place_id for candidate in candidates}
        )
        expected_ids = tuple(str(value) for value in case["expected_ids"])
        link_context = PlaceLinkContext(current=context)
        scores: list[float] | None = None
        geolm_id: str | None = None
        geolm_error: str | None = None
        try:
            scores = _score_candidates(link_context, PlaceMention(name=mention), candidates)
            if len(scores) != len(candidates) or any(not math.isfinite(score) for score in scores):
                raise ValueError("GeoLM returned missing or non-finite candidate scores")
            resolution = await geolm.rank_candidates(
                link_context, PlaceMention(name=mention), candidates
            )
            geolm_id = resolution.match.provider_place_id if resolution.match else None
            ranked_index, ranked_score = max(enumerate(scores), key=lambda item: item[1])
            expected_ranked_id = None
            if ranked_score >= settings.geolm_min_similarity and (
                len(scores) == 1 or ranked_score - sorted(scores, reverse=True)[1] >= 0.04
            ):
                expected_ranked_id = candidates[ranked_index].provider_place_id
            if geolm_id != expected_ranked_id:
                raise RuntimeError(
                    "rank_candidates result disagrees with direct production score/threshold "
                    f"decision ({geolm_id!r} != {expected_ranked_id!r})"
                )
        except Exception as exc:  # noqa: BLE001 - preserve all evaluation failures as errors
            geolm_error = f"{type(exc).__name__}: {exc}"

        lfm_id: str | None = None
        lfm_error: str | None = None
        try:
            selection = await llm.ainvoke(_llm_prompt(context, mention, candidates))
            lfm_id = _choice_id(selection, candidates)
        except Exception as exc:  # noqa: BLE001 - preserve all evaluation failures as errors
            lfm_error = f"{type(exc).__name__}: {exc}"

        tokenizer, _ = geolm._load_linking_encoder()
        cropped = _linker_query(tokenizer, link_context, mention) or ""
        tokenized = tokenizer(cropped, add_special_tokens=True, truncation=False)
        rows.append(
            {
                "mention": mention,
                "condition": case["condition"],
                "intent": case["intent"],
                "context": context,
                "context_chars": len(context),
                "geolm_context_crop": cropped,
                "geolm_crop_chars": len(cropped),
                "geolm_query_tokens_before_limit": len(tokenized["input_ids"]),
                "geolm_query_token_truncated_at_256": len(tokenized["input_ids"]) > 256,
                "candidate_ids": [candidate.provider_place_id for candidate in candidates],
                "candidate_features": [
                    {
                        "id": candidate.provider_place_id,
                        "name": candidate.name,
                        "kind": candidate.kind,
                        "parent_region": candidate.parent_region,
                        "country_code": candidate.country_code,
                    }
                    for candidate in candidates
                ],
                "target_label": case["target_label"],
                "target_ids": target_ids,
                "target_present": target_present,
                "expected_ids": expected_ids,
                "geolm_scores": (
                    {
                        candidate.provider_place_id: round(score, 6)
                        for candidate, score in zip(candidates, scores, strict=True)
                    }
                    if scores is not None and len(scores) == len(candidates)
                    else None
                ),
                "geolm_selected_id": geolm_id,
                "geolm_error": geolm_error,
                "lfm_selected_id": lfm_id,
                "lfm_error": lfm_error,
            }
        )
        payload = {
            "created_at_utc": datetime.now(UTC).isoformat(),
            "models": {
                "geolm": settings.geolm_linking_model,
                "lfm": "lfm3:1.7b via http://127.0.0.1:11434/v1",
            },
            "rows": rows,
        }
        RESULTS_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n")
        print(
            f"[{index}/{len(cases)}] {mention} / {case['condition']}: "
            f"GeoLM={geolm_id or 'ABSTAIN'} LFM={lfm_id or 'ABSTAIN'} "
            f"target={','.join(target_ids) if target_present else 'MISS'}",
            flush=True,
        )
    return payload


if __name__ == "__main__":
    asyncio.run(run())
