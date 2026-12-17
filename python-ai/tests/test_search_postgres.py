import os
from collections.abc import Generator
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from knowledge_ai.database import get_db
from knowledge_ai.embedding_config import EMBEDDING_DIMENSION, EMBEDDING_MODEL_NAME
from knowledge_ai.evaluation import EvaluationCase, RelevanceJudgment, evaluate_ranking
from knowledge_ai.main import app
from knowledge_ai.models import Base, Document, DocumentChunk, DocumentStatus
from knowledge_ai.services.embeddings import get_embedding_provider

TEST_DATABASE_URL = os.getenv("KNOWLEDGE_AI_TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(
    not TEST_DATABASE_URL,
    reason="Set KNOWLEDGE_AI_TEST_DATABASE_URL to run PostgreSQL search integration tests.",
)


class FixedQueryEmbeddingProvider:
    model_name = EMBEDDING_MODEL_NAME
    dimension = EMBEDDING_DIMENSION

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [
            [float(len(text))] + [0.0] * (EMBEDDING_DIMENSION - 1)
            for text in texts
        ]

    def embed_query(self, query: str) -> list[float]:
        if not query:
            raise ValueError("Query must not be empty.")
        return [1.0] + [0.0] * (EMBEDDING_DIMENSION - 1)


@pytest.fixture
def postgres_search_client() -> Generator[tuple[TestClient, sessionmaker[Session]], None, None]:
    if TEST_DATABASE_URL is None:
        pytest.skip("PostgreSQL test database URL is not configured.")

    test_engine = create_engine(TEST_DATABASE_URL)
    with test_engine.begin() as connection:
        connection.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
    Base.metadata.create_all(test_engine)

    test_sessions = sessionmaker(
        bind=test_engine,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )

    def override_get_db() -> Generator[Session, None, None]:
        with test_sessions() as db:
            yield db

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_embedding_provider] = FixedQueryEmbeddingProvider
    with TestClient(app) as client:
        yield client, test_sessions
    app.dependency_overrides.clear()
    test_engine.dispose()


def test_hybrid_search_returns_source_ranks_and_isolates_tenants(
    postgres_search_client: tuple[TestClient, sessionmaker[Session]],
) -> None:
    client, test_sessions = postgres_search_client
    tenant_id = uuid4()
    other_tenant_id = uuid4()
    exact_match_id = uuid4()
    vector_match_id = uuid4()
    foreign_match_id = uuid4()
    query_vector = [1.0] + [0.0] * (EMBEDDING_DIMENSION - 1)
    distant_vector = [0.0, 1.0] + [0.0] * (EMBEDDING_DIMENSION - 2)

    with test_sessions() as db:
        db.add_all(
            [
                Document(
                    id=exact_match_id,
                    tenant_id=tenant_id,
                    original_filename="annual-leave.pdf",
                    content_type="application/pdf",
                    file_size=100,
                    sha256="a" * 64,
                    storage_key=str(exact_match_id),
                    status=DocumentStatus.EMBEDDED.value,
                ),
                Document(
                    id=vector_match_id,
                    tenant_id=tenant_id,
                    original_filename="holiday-calendar.pdf",
                    content_type="application/pdf",
                    file_size=100,
                    sha256="b" * 64,
                    storage_key=str(vector_match_id),
                    status=DocumentStatus.EMBEDDED.value,
                ),
                Document(
                    id=foreign_match_id,
                    tenant_id=other_tenant_id,
                    original_filename="foreign-policy.pdf",
                    content_type="application/pdf",
                    file_size=100,
                    sha256="c" * 64,
                    storage_key=str(foreign_match_id),
                    status=DocumentStatus.EMBEDDED.value,
                ),
            ]
        )
        db.add_all(
            [
                DocumentChunk(
                    document_id=exact_match_id,
                    chunk_index=0,
                    text="Annual leave policy and eligibility.",
                    source_pages=[1],
                    character_count=37,
                    embedding=query_vector,
                    embedding_model=EMBEDDING_MODEL_NAME,
                ),
                DocumentChunk(
                    document_id=vector_match_id,
                    chunk_index=0,
                    text="The vacation calendar lists company holidays.",
                    source_pages=[2],
                    character_count=47,
                    embedding=distant_vector,
                    embedding_model=EMBEDDING_MODEL_NAME,
                ),
                DocumentChunk(
                    document_id=foreign_match_id,
                    chunk_index=0,
                    text="Annual leave policy and eligibility.",
                    source_pages=[1],
                    character_count=37,
                    embedding=query_vector,
                    embedding_model=EMBEDDING_MODEL_NAME,
                ),
            ]
        )
        db.commit()

    response = client.post(
        "/api/v1/search",
        json={
            "tenant_id": str(tenant_id),
            "query": "annual leave",
            "limit": 5,
        },
    )

    assert response.status_code == 200
    body = response.json()
    results = body["results"]
    assert body["tenant_id"] == str(tenant_id)
    assert body["model_name"] == EMBEDDING_MODEL_NAME
    assert {result["document_id"] for result in results} == {
        str(exact_match_id),
        str(vector_match_id),
    }
    assert results[0]["document_id"] == str(exact_match_id)
    assert results[0]["vector_rank"] == 1
    assert results[0]["lexical_rank"] == 1
    assert results[0]["source_pages"] == [1]
    assert results[1]["document_id"] == str(vector_match_id)
    assert results[1]["vector_rank"] == 2
    assert results[1]["lexical_rank"] is None

    evaluation_case = EvaluationCase(
        id="annual-leave",
        tenant_id=tenant_id,
        query="annual leave",
        relevant_chunks=[
            RelevanceJudgment(
                document_id=exact_match_id,
                chunk_index=0,
                relevance=3,
            )
        ],
    )
    metrics = evaluate_ranking(
        evaluation_case,
        [
            (UUID(result["document_id"]), result["chunk_index"])
            for result in results
        ],
        k=5,
    )
    assert metrics.recall_at_k == 1.0
    assert metrics.mrr_at_k == 1.0
    assert metrics.ndcg_at_k == 1.0


def test_german_question_retrieves_ascii_transliterated_document_text(
    postgres_search_client: tuple[TestClient, sessionmaker[Session]],
) -> None:
    client, test_sessions = postgres_search_client
    tenant_id = uuid4()
    relevant_id = uuid4()
    irrelevant_id = uuid4()
    relevant_text = (
        "Ein verlorenes oder gestohlenes Unternehmensgeraet "
        "muss innerhalb von 30 Minuten gemeldet werden."
    )
    irrelevant_text = "Personalakten werden sieben Jahre aufbewahrt."
    query_vector = [1.0] + [0.0] * (EMBEDDING_DIMENSION - 1)
    distant_vector = [0.0, 1.0] + [0.0] * (EMBEDDING_DIMENSION - 2)

    with test_sessions() as db:
        db.add_all(
            [
                Document(
                    id=relevant_id,
                    tenant_id=tenant_id,
                    original_filename="security-policy.pdf",
                    content_type="application/pdf",
                    file_size=100,
                    sha256="d" * 64,
                    storage_key=str(relevant_id),
                    status=DocumentStatus.EMBEDDED.value,
                ),
                Document(
                    id=irrelevant_id,
                    tenant_id=tenant_id,
                    original_filename="records-policy.pdf",
                    content_type="application/pdf",
                    file_size=100,
                    sha256="e" * 64,
                    storage_key=str(irrelevant_id),
                    status=DocumentStatus.EMBEDDED.value,
                ),
            ]
        )
        db.add_all(
            [
                DocumentChunk(
                    document_id=relevant_id,
                    chunk_index=0,
                    text=relevant_text,
                    source_pages=[3],
                    character_count=len(relevant_text),
                    embedding=distant_vector,
                    embedding_model=EMBEDDING_MODEL_NAME,
                ),
                DocumentChunk(
                    document_id=irrelevant_id,
                    chunk_index=0,
                    text=irrelevant_text,
                    source_pages=[6],
                    character_count=len(irrelevant_text),
                    embedding=query_vector,
                    embedding_model=EMBEDDING_MODEL_NAME,
                ),
            ]
        )
        db.commit()

    response = client.post(
        "/api/v1/search",
        json={
            "tenant_id": str(tenant_id),
            "query": "Was muss ich tun, wenn mein Unternehmensgerät verloren geht?",
            "limit": 5,
        },
    )

    assert response.status_code == 200
    results = response.json()["results"]
    assert results[0]["document_id"] == str(relevant_id)
    assert results[0]["source_pages"] == [3]
    assert results[0]["lexical_rank"] == 1
