from uuid import uuid4

import pytest
from pydantic import ValidationError

from knowledge_ai.embedding_config import EMBEDDING_MODEL_NAME
from knowledge_ai.mcp_server import (
    DocumentSearchToolRequest,
    search_documents,
)
from knowledge_ai.services.hybrid_search import (
    FusedSearchHit,
    SearchCandidate,
)


class FixedEmbeddingProvider:
    model_name = EMBEDDING_MODEL_NAME
    dimension = 768

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [[1.0] * 768 for _ in texts]

    def embed_query(self, text: str) -> list[float]:
        return [1.0] * 768


def test_mcp_search_request_validates_tenant_query_and_limit() -> None:
    tenant_id = uuid4()

    request = DocumentSearchToolRequest(
        tenant_id=tenant_id,
        query="Urlaubsantrag",
        limit=3,
    )

    assert request.tenant_id == tenant_id
    assert request.limit == 3

    with pytest.raises(ValidationError):
        DocumentSearchToolRequest(
            tenant_id=tenant_id,
            query=" ",
            limit=3,
        )
    with pytest.raises(ValidationError):
        DocumentSearchToolRequest(
            tenant_id=tenant_id,
            query="Urlaubsantrag",
            limit=21,
        )


def test_mcp_search_returns_structured_sources(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    tenant_id = uuid4()
    document_id = uuid4()
    hit = FusedSearchHit(
        candidate=SearchCandidate(
            document_id=document_id,
            chunk_index=2,
            original_filename="urlaub.pdf",
            text="Der Urlaubsantrag wird von der Fuehrungskraft genehmigt.",
            source_pages=[4, 5],
        ),
        score=0.031,
        vector_rank=1,
        lexical_rank=2,
    )
    from knowledge_ai import mcp_server

    monkeypatch.setattr(mcp_server, "hybrid_search", lambda *_args: [hit])

    result = search_documents(
        request=DocumentSearchToolRequest(
            tenant_id=tenant_id,
            query="Wer genehmigt Urlaub?",
            limit=5,
        ),
        db=object(),  # type: ignore[arg-type]
        embedding_provider=FixedEmbeddingProvider(),
    )

    assert result["tenant_id"] == str(tenant_id)
    assert result["model_name"] == EMBEDDING_MODEL_NAME
    assert result["results"] == [
        {
            "document_id": str(document_id),
            "original_filename": "urlaub.pdf",
            "chunk_index": 2,
            "text": "Der Urlaubsantrag wird von der Fuehrungskraft genehmigt.",
            "source_pages": [4, 5],
            "score": 0.031,
            "vector_rank": 1,
            "lexical_rank": 2,
        }
    ]
