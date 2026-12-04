import hashlib
from collections.abc import Generator
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from knowledge_ai.database import get_db
from knowledge_ai.main import app
from knowledge_ai.models import Base, Document, DocumentChunk, DocumentPage
from knowledge_ai.routers import documents
from knowledge_ai.config import Settings
from knowledge_ai.embedding_config import EMBEDDING_DIMENSION, EMBEDDING_MODEL_NAME
from knowledge_ai.services.embeddings import get_embedding_provider
from knowledge_ai.services import pdf_extraction

TEST_TENANT_ID = uuid4()


def _make_text_pdf(page_texts: list[str]) -> bytes:
    page_ids = [4 + index * 2 for index in range(len(page_texts))]
    children = " ".join(f"{page_id} 0 R" for page_id in page_ids)
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        f"<< /Type /Pages /Kids [{children}] /Count {len(page_ids)} >>".encode(),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]

    for page_id, text in zip(page_ids, page_texts):
        content_id = page_id + 1
        page = (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 144] "
            f"/Resources << /Font << /F1 3 0 R >> >> "
            f"/Contents {content_id} 0 R >>"
        ).encode()
        content = f"BT /F1 12 Tf 72 72 Td ({text}) Tj ET".encode()
        stream = (
            f"<< /Length {len(content)} >>\nstream\n".encode()
            + content
            + b"\nendstream"
        )
        objects.extend((page, stream))

    pdf = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for object_number, content in enumerate(objects, start=1):
        offsets.append(len(pdf))
        pdf.extend(f"{object_number} 0 obj\n".encode())
        pdf.extend(content)
        pdf.extend(b"\nendobj\n")

    xref_offset = len(pdf)
    pdf.extend(f"xref\n0 {len(offsets)}\n".encode())
    pdf.extend(b"0000000000 65535 f \n")
    for offset in offsets[1:]:
        pdf.extend(f"{offset:010d} 00000 n \n".encode())
    pdf.extend(
        f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\n"
        f"startxref\n{xref_offset}\n%%EOF\n".encode()
    )
    return bytes(pdf)


@pytest.fixture
def test_sessions() -> Generator[sessionmaker[Session], None, None]:
    test_engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(test_engine)
    sessions = sessionmaker(
        bind=test_engine,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )
    yield sessions
    test_engine.dispose()


@pytest.fixture
def client(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    test_sessions: sessionmaker[Session],
) -> Generator[TestClient, None, None]:
    def override_get_db() -> Generator[Session, None, None]:
        db = test_sessions()
        try:
            yield db
        finally:
            db.close()

    monkeypatch.setattr(
        documents,
        "settings",
        Settings(
            database_url="sqlite://",
            document_storage_dir=tmp_path / "documents",
        ),
    )
    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()


def test_upload_stores_pdf_and_tenant_metadata(
    client: TestClient,
    tmp_path: Path,
) -> None:
    pdf_content = b"%PDF-1.7\nexample document"
    response = client.post(
        "/api/v1/documents",
        data={"tenant_id": str(TEST_TENANT_ID)},
        files={"file": ("handbook.pdf", pdf_content, "application/pdf")},
    )

    assert response.status_code == 201
    body = response.json()
    assert body["tenant_id"] == str(TEST_TENANT_ID)
    assert body["original_filename"] == "handbook.pdf"
    assert body["content_type"] == "application/pdf"
    assert body["file_size"] == len(pdf_content)
    assert body["sha256"] == hashlib.sha256(pdf_content).hexdigest()
    assert body["status"] == "RECEIVED"
    assert (tmp_path / "documents" / f'{body["id"]}.pdf').read_bytes() == pdf_content


@pytest.mark.parametrize(
    ("filename", "content", "expected_status"),
    [
        ("handbook.txt", b"%PDF-1.7\nnot a PDF extension", 415),
        ("handbook.pdf", b"not a PDF", 415),
    ],
)
def test_upload_rejects_non_pdf(
    client: TestClient,
    tmp_path: Path,
    filename: str,
    content: bytes,
    expected_status: int,
) -> None:
    response = client.post(
        "/api/v1/documents",
        data={"tenant_id": str(TEST_TENANT_ID)},
        files={"file": (filename, content, "application/pdf")},
    )

    assert response.status_code == expected_status
    assert not list((tmp_path / "documents").glob("*"))


def test_upload_rejects_files_over_limit_and_cleans_staging_file(
    client: TestClient,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(documents, "MAX_UPLOAD_BYTES", 8)
    response = client.post(
        "/api/v1/documents",
        data={"tenant_id": str(TEST_TENANT_ID)},
        files={"file": ("large.pdf", b"%PDF-1.7\nmore", "application/pdf")},
    )

    assert response.status_code == 413
    assert not list((tmp_path / "documents").glob("*"))


def test_upload_persists_metadata_for_follow_up_queries(
    client: TestClient,
    test_sessions: sessionmaker[Session],
) -> None:
    response = client.post(
        "/api/v1/documents",
        data={"tenant_id": str(TEST_TENANT_ID)},
        files={"file": ("handbook.pdf", b"%PDF-1.7\nexample", "application/pdf")},
    )

    assert response.status_code == 201
    with test_sessions() as db:
        document = db.scalar(
            select(Document).where(Document.tenant_id == TEST_TENANT_ID)
        )
        assert document is not None
        assert document.id == UUID(response.json()["id"])


def test_extract_pdf_persists_page_text_and_is_idempotent(
    client: TestClient,
    test_sessions: sessionmaker[Session],
) -> None:
    pdf_content = _make_text_pdf(["First page text", "Second page text"])
    upload_response = client.post(
        "/api/v1/documents",
        data={"tenant_id": str(TEST_TENANT_ID)},
        files={"file": ("handbook.pdf", pdf_content, "application/pdf")},
    )
    document_id = upload_response.json()["id"]

    extraction_response = client.post(
        f"/api/v1/documents/{document_id}/extract",
        params={"tenant_id": str(TEST_TENANT_ID)},
    )
    repeated_response = client.post(
        f"/api/v1/documents/{document_id}/extract",
        params={"tenant_id": str(TEST_TENANT_ID)},
    )

    assert extraction_response.status_code == 200
    assert extraction_response.json() == repeated_response.json()
    assert extraction_response.json()["status"] == "EXTRACTED"
    assert extraction_response.json()["page_count"] == 2
    assert extraction_response.json()["total_characters"] == len(
        "First page textSecond page text"
    )

    pages_response = client.get(
        f"/api/v1/documents/{document_id}/pages",
        params={"tenant_id": str(TEST_TENANT_ID)},
    )
    assert pages_response.status_code == 200
    assert [page["page_number"] for page in pages_response.json()] == [1, 2]
    assert [page["text"].strip() for page in pages_response.json()] == [
        "First page text",
        "Second page text",
    ]
    with test_sessions() as db:
        stored_pages = db.scalars(
            select(DocumentPage).where(
                DocumentPage.document_id == UUID(document_id)
            )
        ).all()
        assert len(stored_pages) == 2


def test_extraction_failure_marks_document_failed(
    client: TestClient,
    test_sessions: sessionmaker[Session],
) -> None:
    upload_response = client.post(
        "/api/v1/documents",
        data={"tenant_id": str(TEST_TENANT_ID)},
        files={"file": ("not-really.pdf", b"%PDF-1.7\ninvalid", "application/pdf")},
    )
    document_id = upload_response.json()["id"]

    response = client.post(
        f"/api/v1/documents/{document_id}/extract",
        params={"tenant_id": str(TEST_TENANT_ID)},
    )

    assert response.status_code == 422
    assert response.json()["detail"] == "The uploaded file could not be parsed as a PDF."
    with test_sessions() as db:
        document = db.get(Document, UUID(document_id))
        assert document is not None
        assert document.status == "FAILED"


def test_extraction_is_scoped_to_the_requested_tenant(client: TestClient) -> None:
    upload_response = client.post(
        "/api/v1/documents",
        data={"tenant_id": str(TEST_TENANT_ID)},
        files={
            "file": (
                "handbook.pdf",
                _make_text_pdf(["Tenant-only text"]),
                "application/pdf",
            )
        },
    )
    document_id = upload_response.json()["id"]

    response = client.post(
        f"/api/v1/documents/{document_id}/extract",
        params={"tenant_id": str(uuid4())},
    )

    assert response.status_code == 404


def test_extraction_rejects_documents_over_page_limit(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(pdf_extraction, "MAX_PDF_PAGES", 1)
    upload_response = client.post(
        "/api/v1/documents",
        data={"tenant_id": str(TEST_TENANT_ID)},
        files={
            "file": (
                "handbook.pdf",
                _make_text_pdf(["Page one", "Page two"]),
                "application/pdf",
            )
        },
    )
    document_id = upload_response.json()["id"]

    response = client.post(
        f"/api/v1/documents/{document_id}/extract",
        params={"tenant_id": str(TEST_TENANT_ID)},
    )

    assert response.status_code == 422
    assert "1-page extraction limit" in response.json()["detail"]


def test_chunk_endpoint_persists_source_pages_and_is_idempotent(
    client: TestClient,
    test_sessions: sessionmaker[Session],
) -> None:
    upload_response = client.post(
        "/api/v1/documents",
        data={"tenant_id": str(TEST_TENANT_ID)},
        files={
            "file": (
                "handbook.pdf",
                _make_text_pdf(["The first page contains policy text."]),
                "application/pdf",
            )
        },
    )
    document_id = upload_response.json()["id"]
    extract_response = client.post(
        f"/api/v1/documents/{document_id}/extract",
        params={"tenant_id": str(TEST_TENANT_ID)},
    )
    assert extract_response.status_code == 200

    chunk_response = client.post(
        f"/api/v1/documents/{document_id}/chunk",
        params={"tenant_id": str(TEST_TENANT_ID)},
    )
    repeated_response = client.post(
        f"/api/v1/documents/{document_id}/chunk",
        params={"tenant_id": str(TEST_TENANT_ID)},
    )

    assert chunk_response.status_code == 200
    assert chunk_response.json() == repeated_response.json()
    assert chunk_response.json()["status"] == "CHUNKED"
    assert chunk_response.json()["chunk_count"] == 1

    chunks_response = client.get(
        f"/api/v1/documents/{document_id}/chunks",
        params={"tenant_id": str(TEST_TENANT_ID)},
    )
    assert chunks_response.status_code == 200
    assert chunks_response.json()[0]["source_pages"] == [1]
    with test_sessions() as db:
        stored_chunks = db.scalars(
            select(DocumentChunk).where(
                DocumentChunk.document_id == UUID(document_id)
            )
        ).all()
        assert len(stored_chunks) == 1


def test_chunk_endpoint_requires_successful_extraction(client: TestClient) -> None:
    upload_response = client.post(
        "/api/v1/documents",
        data={"tenant_id": str(TEST_TENANT_ID)},
        files={"file": ("handbook.pdf", b"%PDF-1.7\nexample", "application/pdf")},
    )
    document_id = upload_response.json()["id"]

    response = client.post(
        f"/api/v1/documents/{document_id}/chunk",
        params={"tenant_id": str(TEST_TENANT_ID)},
    )

    assert response.status_code == 409


def test_embedding_endpoint_persists_vectors_and_is_idempotent(
    client: TestClient,
    test_sessions: sessionmaker[Session],
) -> None:
    class FakeEmbeddingProvider:
        model_name = EMBEDDING_MODEL_NAME
        dimension = EMBEDDING_DIMENSION

        def embed_documents(self, texts: list[str]) -> list[list[float]]:
            return [
                [float(index + 1)] + [0.0] * (EMBEDDING_DIMENSION - 1)
                for index, _ in enumerate(texts)
            ]

        def embed_query(self, text: str) -> list[float]:
            return [1.0] + [0.0] * (EMBEDDING_DIMENSION - 1)

    app.dependency_overrides[get_embedding_provider] = FakeEmbeddingProvider
    upload_response = client.post(
        "/api/v1/documents",
        data={"tenant_id": str(TEST_TENANT_ID)},
        files={
            "file": (
                "handbook.pdf",
                _make_text_pdf(["Keep company data private."]),
                "application/pdf",
            )
        },
    )
    document_id = upload_response.json()["id"]
    extract_response = client.post(
        f"/api/v1/documents/{document_id}/extract",
        params={"tenant_id": str(TEST_TENANT_ID)},
    )
    assert extract_response.status_code == 200
    chunk_response = client.post(
        f"/api/v1/documents/{document_id}/chunk",
        params={"tenant_id": str(TEST_TENANT_ID)},
    )
    assert chunk_response.status_code == 200

    embedding_response = client.post(
        f"/api/v1/documents/{document_id}/embed",
        params={"tenant_id": str(TEST_TENANT_ID)},
    )
    repeated_response = client.post(
        f"/api/v1/documents/{document_id}/embed",
        params={"tenant_id": str(TEST_TENANT_ID)},
    )

    assert embedding_response.status_code == 200
    assert embedding_response.json() == repeated_response.json()
    assert embedding_response.json()["status"] == "EMBEDDED"
    assert embedding_response.json()["embedded_chunk_count"] == 1
    assert embedding_response.json()["model_name"] == EMBEDDING_MODEL_NAME
    assert embedding_response.json()["dimension"] == EMBEDDING_DIMENSION
    with test_sessions() as db:
        stored_chunk = db.get(DocumentChunk, (UUID(document_id), 0))
        assert stored_chunk is not None
        assert stored_chunk.embedding_model == EMBEDDING_MODEL_NAME
        assert stored_chunk.embedding is not None
        assert len(stored_chunk.embedding) == EMBEDDING_DIMENSION
        assert stored_chunk.embedding[0] == 1.0


def test_embedding_endpoint_requires_chunks(client: TestClient) -> None:
    upload_response = client.post(
        "/api/v1/documents",
        data={"tenant_id": str(TEST_TENANT_ID)},
        files={"file": ("handbook.pdf", b"%PDF-1.7\nexample", "application/pdf")},
    )
    document_id = upload_response.json()["id"]

    response = client.post(
        f"/api/v1/documents/{document_id}/embed",
        params={"tenant_id": str(TEST_TENANT_ID)},
    )

    assert response.status_code == 409
