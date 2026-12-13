"""Offline checks for the opt-in place-linking evaluation artifacts."""

import json
from pathlib import Path

import pytest
from backend.places import PlaceCandidate

EVAL_DIR = Path(__file__).parent

pytestmark = pytest.mark.model_eval


def test_frozen_candidates_are_production_model_inputs() -> None:
    """Validate the compact public-data fixture without contacting Nominatim."""
    snapshot = json.loads((EVAL_DIR / "fixtures" / "candidates.json").read_text(encoding="utf-8"))
    regions = snapshot["regions"]
    assert len(regions) == 10
    assert {row["mention"] for row in regions} == {
        "Hakuba",
        "Paris",
        "Cambridge",
        "Richmond",
        "Springfield",
        "Victoria",
        "Hamilton",
        "San Jose",
        "Santiago",
        "Florence",
    }
    for row in regions:
        assert row["query"] == {
            "q": row["mention"],
            "format": "jsonv2",
            "addressdetails": "1",
            "polygon_geojson": "1",
            "limit": "5",
        }
        assert 1 <= row["candidate_count"] <= 5
        candidates = tuple(PlaceCandidate.model_validate(item) for item in row["candidates"])
        assert all(candidate.provider == "nominatim_public" for candidate in candidates)
        assert all(candidate.provider_place_id for candidate in candidates)
        assert all(candidate.name != "Hakuba Valley" for candidate in candidates)


def test_latest_results_have_separate_model_choices_and_gold() -> None:
    """Check saved live results when present; never launch model calls from pytest."""
    results_path = EVAL_DIR / "results" / "latest.json"
    if not results_path.exists():
        pytest.skip("No saved live evaluation results")
    results = json.loads(results_path.read_text(encoding="utf-8"))
    assert results["models"]["lfm"] == "lfm3:1.7b via http://127.0.0.1:11434/v1"
    assert len(results["rows"]) == 80
    for row in results["rows"]:
        assert "geolm_selected_id" in row
        assert "lfm_selected_id" in row
        assert row["intent"] in {"ambiguous", "linkable"}
        assert set(row["candidate_ids"]) >= set(row["target_ids"])
