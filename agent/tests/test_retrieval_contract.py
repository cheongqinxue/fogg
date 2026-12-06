from __future__ import annotations


import pytest
from pydantic import ValidationError
from backend.memory.retrieval import RetrievalPoint, RetrievalQuery, SearchHit


def test_retrieval_point_is_identity_agnostic_and_accepts_multimodal_payload() -> None:
    point = RetrievalPoint(
        point_id="idea:00000000-0000-0000-0000-000000000002",
        content={
            "text": "Skiing near Hakuba",
            "image": {"storage_key": "captures/hakuba.jpg"},
            "video": None,
        },
        metadata={"source_kind": "idea"},
    )

    assert point.content["text"] == "Skiing near Hakuba"
    assert point.metadata["source_kind"] == "idea"


def test_retrieval_contract_models_reject_unknown_fields() -> None:
    with pytest.raises(ValidationError):
        RetrievalQuery(content={"text": "Nagano"}, account_id="unexpected")

    with pytest.raises(ValidationError):
        SearchHit(point_id="idea:1", score=0.9, embedding=[0.1, 0.2])
