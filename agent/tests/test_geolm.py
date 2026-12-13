"""Exercise the GeoLM adapter without downloading or running either checkpoint."""

import re
from unittest.mock import Mock

import pytest
from backend.places import PlaceCandidate, PlaceLinkContext, PlaceMention, geolm


async def test_disabled_geolm_leaves_checkpoints_unloaded(monkeypatch: pytest.MonkeyPatch) -> None:
    """The disabled path can run without optional model dependencies or downloads."""
    monkeypatch.setenv("GEOLM_ENABLED", "false")
    load_recognizer = Mock(side_effect=AssertionError("recognizer should stay unloaded"))
    load_linker = Mock(side_effect=AssertionError("linker should stay unloaded"))
    monkeypatch.setattr(geolm, "_load_recognition_pipeline", load_recognizer)
    monkeypatch.setattr(geolm, "_load_linking_encoder", load_linker)

    mention = PlaceMention(name="Hakuba")
    candidate = PlaceCandidate(name="Hakuba", provider="fixture")
    assert await geolm.recognize_toponyms("Could we visit Hakuba?") == ()
    assert (
        await geolm.rank_candidates(
            PlaceLinkContext(current="Could we visit Hakuba?"), mention, (candidate,)
        )
    ).match is None


async def test_recognition_preserves_source_text_and_span(monkeypatch: pytest.MonkeyPatch) -> None:
    """Normalize the tokenizer result without losing the original spelling."""
    monkeypatch.setenv("GEOLM_ENABLED", "true")
    text = "Is Zenkōji Temple in Nagano?"
    infer = Mock(
        return_value=[
            {
                "entity_group": "Topo",
                "word": "Zen ##ko ##ji Temple",
                "start": 3,
                "end": 17,
                "score": 0.99,
            },
            {"entity_group": "Topo", "word": "Nagano", "start": 21, "end": 27, "score": 0.99},
            {"entity_group": "O", "word": "Is", "start": 0, "end": 2, "score": 0.99},
            {"entity_group": "Topo", "word": "Invalid", "start": 20, "end": 100, "score": 0.99},
        ]
    )
    monkeypatch.setattr(geolm, "_load_recognition_pipeline", lambda *_: infer)

    mentions = await geolm.recognize_toponyms(text)

    assert [(mention.name, mention.start, mention.end) for mention in mentions] == [
        ("Zenkōji Temple", 3, 17),
        ("Nagano", 21, 27),
    ]
    infer.assert_called_once()
    assert infer.call_args.args[0] == text


@pytest.mark.parametrize(
    ("scores", "winner"),
    [
        ([0.65, 0.82], 1),
        ([0.78, 0.79], None),
        ([0.45], None),
        ([0.82], 0),
        ([float("nan")], None),
    ],
)
async def test_linker_requires_a_confident_match(
    monkeypatch: pytest.MonkeyPatch, scores: list[float], winner: int | None
) -> None:
    """Low scores and near ties leave a mention unresolved."""
    monkeypatch.setenv("GEOLM_ENABLED", "true")
    monkeypatch.setenv("GEOLM_MIN_SIMILARITY", "0.7")
    candidates = (
        PlaceCandidate(name="Paris", country_code="FR", provider="fixture"),
        PlaceCandidate(name="Paris", country_code="US", parent_region="Texas", provider="fixture"),
    )[: len(scores)]
    score = Mock(return_value=scores)
    monkeypatch.setattr(geolm, "_score_candidates", score)
    mention = PlaceMention(name="Paris")
    context = PlaceLinkContext(
        current="We're driving through Texas and thinking of stopping in Paris."
    )

    result = await geolm.rank_candidates(context, mention, candidates)

    assert result.match == (candidates[winner] if winner is not None else None)
    score.assert_called_once_with(context, mention, candidates)


def test_linker_query_preserves_current_mention_and_drops_oldest_context(monkeypatch) -> None:
    class Tokenizer:
        def num_special_tokens_to_add(self, *, pair):
            return 2

        def __call__(self, text, **_kwargs):
            offsets = [match.span() for match in re.finditer(r"\S+", text)]
            return {"offset_mapping": offsets, "input_ids": list(range(len(offsets)))}

    monkeypatch.setattr(geolm, "_LINKER_MAX_TOKENS", 10)
    tokenizer = Tokenizer()
    context = PlaceLinkContext(
        current="Can we visit Paris?",
        previous=("Driving through Texas", "Older unrelated discussion"),
    )
    assert geolm._linker_query(tokenizer, context, "Paris") == (
        "Can we visit Paris?\n\nDriving through Texas"
    )
    long_current = PlaceLinkContext(current="very " * 20 + "Paris " + "long " * 20)
    query = geolm._linker_query(tokenizer, long_current, "Paris")
    assert "Paris" in query.split()
    assert len(query.split()) == 8
