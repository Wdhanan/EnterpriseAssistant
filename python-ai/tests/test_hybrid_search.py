from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from knowledge_ai.embedding_config import EMBEDDING_DIMENSION
from knowledge_ai.main import app
from knowledge_ai.services.embeddings import FastEmbedProvider
from knowledge_ai.services.hybrid_search import (
    SearchCandidate,
    _build_lexical_query,
    reciprocal_rank_fusion,
)


def _candidate(
    text: str,
    *,
    document_sha256: str | None = None,
) -> SearchCandidate:
    return SearchCandidate(
        document_id=uuid4(),
        chunk_index=0,
        original_filename="handbook.pdf",
        text=text,
        source_pages=[1],
        document_sha256=document_sha256,
    )


def test_reciprocal_rank_fusion_prefers_candidates_found_by_both_searches() -> None:
    shared = _candidate("Found by vector and lexical search")
    vector_only = _candidate("Found by vector search")
    lexical_only = _candidate("Found by lexical search")

    results = reciprocal_rank_fusion(
        [shared, vector_only],
        [shared, lexical_only],
        limit=3,
    )

    assert results[0].candidate == shared
    assert {result.candidate.text for result in results[1:]} == {
        vector_only.text,
        lexical_only.text,
    }
    assert results[0].score == pytest.approx(2 / 61)
    assert results[0].vector_rank == 1
    assert results[0].lexical_rank == 1
    vector_hit = next(result for result in results if result.candidate == vector_only)
    lexical_hit = next(result for result in results if result.candidate == lexical_only)
    assert vector_hit.vector_rank == 2
    assert vector_hit.lexical_rank is None
    assert lexical_hit.vector_rank is None
    assert lexical_hit.lexical_rank == 2


def test_reciprocal_rank_fusion_rejects_non_positive_result_limit() -> None:
    with pytest.raises(ValueError, match="at least one"):
        reciprocal_rank_fusion([], [], limit=0)


def test_reciprocal_rank_fusion_deduplicates_identical_uploaded_documents() -> None:
    duplicate_hash = "a" * 64
    duplicate_one = _candidate(
        "Report a lost company device within 30 minutes.",
        document_sha256=duplicate_hash,
    )
    duplicate_two = _candidate(
        "Report a lost company device within 30 minutes.",
        document_sha256=duplicate_hash,
    )
    other = _candidate("Unrelated policy text.")

    results = reciprocal_rank_fusion(
        [duplicate_one, duplicate_two, other],
        [duplicate_two, other],
        limit=5,
    )

    assert len(results) == 2
    assert results[0].candidate == duplicate_one
    assert results[0].vector_rank == 1
    assert results[0].lexical_rank == 1
    assert results[1].candidate == other
    assert results[1].vector_rank == 2
    assert results[1].lexical_rank == 2


def test_lexical_query_matches_german_umlauts_and_word_variants() -> None:
    assert _build_lexical_query(
        "Was muss ich tun, wenn mein Unternehmensgerät verloren geht?"
    ) == "unternehmensgeraet:* | verloren:* | geht:*"


def test_fastembed_provider_uses_query_embedding_method(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class FakeModel:
        def embed(self, texts: list[str]) -> list[list[float]]:
            return [[float(len(texts[0]))] + [0.0] * (EMBEDDING_DIMENSION - 1)]

        def query_embed(self, query: list[str]) -> list[list[float]]:
            if query != ["annual leave"]:
                raise AssertionError(f"Unexpected query input: {query!r}")
            return [[1.0] + [0.0] * (EMBEDDING_DIMENSION - 1)]

    provider = FastEmbedProvider()
    monkeypatch.setattr(provider, "_model", FakeModel())

    vector = provider.embed_query("annual leave")

    assert len(vector) == EMBEDDING_DIMENSION
    assert vector[0] == 1.0


@pytest.mark.parametrize(
    ("body", "detail"),
    [
        (
            {"tenant_id": str(uuid4()), "query": "   "},
            "String should have at least 1 character",
        ),
        (
            {"tenant_id": str(uuid4()), "query": "policy", "limit": 21},
            "Input should be less than or equal to 20",
        ),
    ],
)
def test_search_rejects_invalid_request_before_running_search(
    body: dict[str, object],
    detail: str,
) -> None:
    with TestClient(app) as client:
        response = client.post("/api/v1/search", json=body)

    assert response.status_code == 422
    assert detail in str(response.json()["detail"])
