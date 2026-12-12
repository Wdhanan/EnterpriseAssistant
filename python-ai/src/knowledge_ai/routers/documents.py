import hashlib
from http import HTTPStatus
from pathlib import Path
from uuid import UUID, uuid4

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    UploadFile,
    status,
)
from sqlalchemy import delete, func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from knowledge_ai.config import settings
from knowledge_ai.database import get_db
from knowledge_ai.embedding_config import EMBEDDING_DIMENSION
from knowledge_ai.models import Document, DocumentChunk, DocumentPage, DocumentStatus
from knowledge_ai.schemas import (
    ChunkingResponse,
    DocumentChunkResponse,
    DocumentPageResponse,
    DocumentResponse,
    EmbeddingResponse,
    ExtractionResponse,
)
from knowledge_ai.services.chunking import chunk_pages
from knowledge_ai.services.embeddings import (
    EmbeddingProvider,
    get_embedding_provider,
)
from knowledge_ai.services.pdf_extraction import PdfExtractionError, extract_pdf_pages

router = APIRouter(prefix="/api/v1/documents", tags=["documents"])
MAX_UPLOAD_BYTES = 25 * 1024 * 1024
READ_CHUNK_BYTES = 64 * 1024


def _find_document(
    db: Session,
    document_id: UUID,
    tenant_id: UUID,
    *,
    lock: bool = False,
) -> Document:
    statement = select(Document).where(
        Document.id == document_id,
        Document.tenant_id == tenant_id,
    )
    if lock:
        statement = statement.with_for_update()
    document = db.scalar(statement)
    if document is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document not found.",
        )
    return document


def _extraction_summary(db: Session, document: Document) -> ExtractionResponse:
    pages = db.scalars(
        select(DocumentPage)
        .where(DocumentPage.document_id == document.id)
        .order_by(DocumentPage.page_number)
    ).all()
    return ExtractionResponse(
        document_id=document.id,
        tenant_id=document.tenant_id,
        status=DocumentStatus(document.status),
        page_count=len(pages),
        total_characters=sum(page.character_count for page in pages),
    )


def _chunking_summary(db: Session, document: Document) -> ChunkingResponse:
    chunks = db.scalars(
        select(DocumentChunk)
        .where(DocumentChunk.document_id == document.id)
        .order_by(DocumentChunk.chunk_index)
    ).all()
    return ChunkingResponse(
        document_id=document.id,
        tenant_id=document.tenant_id,
        status=DocumentStatus(document.status),
        chunk_count=len(chunks),
        total_characters=sum(chunk.character_count for chunk in chunks),
    )


def _embedding_summary(
    db: Session,
    document: Document,
    provider: EmbeddingProvider,
) -> EmbeddingResponse:
    embedded_chunk_count = db.scalar(
        select(func.count())
        .select_from(DocumentChunk)
        .where(
            DocumentChunk.document_id == document.id,
            DocumentChunk.embedding.is_not(None),
        )
    )
    return EmbeddingResponse(
        document_id=document.id,
        tenant_id=document.tenant_id,
        status=DocumentStatus(document.status),
        embedded_chunk_count=embedded_chunk_count or 0,
        model_name=provider.model_name,
        dimension=provider.dimension,
    )


@router.post(
    "",
    response_model=DocumentResponse,
    status_code=status.HTTP_201_CREATED,
)
def upload_document(
    tenant_id: UUID = Form(...),
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
) -> Document:
    if not file.filename:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="A PDF filename is required.",
        )

    original_filename = file.filename.replace("\\", "/").rsplit("/", 1)[-1]
    if (
        not original_filename
        or len(original_filename) > 255
        or Path(original_filename).suffix.casefold() != ".pdf"
    ):
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="Only files with a .pdf extension are accepted.",
        )

    storage_key = str(uuid4())
    storage_dir = settings.document_storage_dir
    staging_path: Path | None = None
    final_path = storage_dir / f"{storage_key}.pdf"

    try:
        storage_dir.mkdir(parents=True, exist_ok=True)
        staging_path = storage_dir / f"{storage_key}.part"
        total_bytes = 0
        header = bytearray()
        digest = hashlib.sha256()

        with staging_path.open("xb") as staged_file:
            while chunk := file.file.read(READ_CHUNK_BYTES):
                total_bytes += len(chunk)
                if total_bytes > MAX_UPLOAD_BYTES:
                    raise HTTPException(
                        status_code=HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
                        detail=f"PDF exceeds the {MAX_UPLOAD_BYTES}-byte upload limit.",
                    )

                if len(header) < 5:
                    header.extend(chunk[: 5 - len(header)])
                staged_file.write(chunk)
                digest.update(chunk)

        if total_bytes == 0 or not header.startswith(b"%PDF-"):
            raise HTTPException(
                status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
                detail="The uploaded file does not have a PDF signature.",
            )

        staging_path.replace(final_path)
        document = Document(
            id=UUID(storage_key),
            tenant_id=tenant_id,
            original_filename=original_filename,
            content_type="application/pdf",
            file_size=total_bytes,
            sha256=digest.hexdigest(),
            storage_key=storage_key,
            status=DocumentStatus.RECEIVED.value,
        )
        db.add(document)
        db.commit()
        return document
    except SQLAlchemyError:
        db.rollback()
        if final_path.exists():
            final_path.unlink()
        raise
    finally:
        if staging_path is not None and staging_path.exists():
            staging_path.unlink()


@router.post(
    "/{document_id}/extract",
    response_model=ExtractionResponse,
)
def extract_document(
    document_id: UUID,
    tenant_id: UUID = Query(...),
    db: Session = Depends(get_db),
) -> ExtractionResponse:
    document = _find_document(db, document_id, tenant_id, lock=True)
    if document.status == DocumentStatus.EXTRACTED.value:
        return _extraction_summary(db, document)
    if document.status == DocumentStatus.EXTRACTING.value:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Document extraction is already in progress.",
        )

    pdf_path = settings.document_storage_dir / f"{document.storage_key}.pdf"
    if not pdf_path.is_file():
        document.status = DocumentStatus.FAILED.value
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Stored PDF file is unavailable.",
        )

    document.status = DocumentStatus.EXTRACTING.value
    try:
        extracted_pages = extract_pdf_pages(pdf_path)
    except PdfExtractionError as exc:
        document.status = DocumentStatus.FAILED.value
        db.commit()
        raise HTTPException(
            status_code=HTTPStatus.UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc

    try:
        db.execute(
            delete(DocumentPage).where(DocumentPage.document_id == document.id)
        )
        db.add_all(
            DocumentPage(
                document_id=document.id,
                page_number=page.page_number,
                text=page.text,
                character_count=len(page.text),
            )
            for page in extracted_pages
        )
        document.status = DocumentStatus.EXTRACTED.value
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        raise

    return _extraction_summary(db, document)


@router.get(
    "/{document_id}/pages",
    response_model=list[DocumentPageResponse],
)
def get_document_pages(
    document_id: UUID,
    tenant_id: UUID = Query(...),
    db: Session = Depends(get_db),
) -> list[DocumentPage]:
    document = _find_document(db, document_id, tenant_id)
    if document.status != DocumentStatus.EXTRACTED.value:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Document text has not been extracted.",
        )

    return db.scalars(
        select(DocumentPage)
        .where(DocumentPage.document_id == document.id)
        .order_by(DocumentPage.page_number)
    ).all()


@router.post(
    "/{document_id}/chunk",
    response_model=ChunkingResponse,
)
def chunk_document(
    document_id: UUID,
    tenant_id: UUID = Query(...),
    db: Session = Depends(get_db),
) -> ChunkingResponse:
    document = _find_document(db, document_id, tenant_id, lock=True)
    if document.status == DocumentStatus.CHUNKED.value:
        return _chunking_summary(db, document)

    pages = db.scalars(
        select(DocumentPage)
        .where(DocumentPage.document_id == document.id)
        .order_by(DocumentPage.page_number)
    ).all()
    if document.status != DocumentStatus.EXTRACTED.value and not (
        document.status == DocumentStatus.FAILED.value and pages
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Extract document text before creating chunks.",
        )

    document.status = DocumentStatus.CHUNKING.value
    text_chunks = chunk_pages(
        [(page.page_number, page.text) for page in pages]
    )
    try:
        db.execute(
            delete(DocumentChunk).where(DocumentChunk.document_id == document.id)
        )
        db.add_all(
            DocumentChunk(
                document_id=document.id,
                chunk_index=chunk.chunk_index,
                text=chunk.text,
                source_pages=chunk.source_pages,
                character_count=len(chunk.text),
            )
            for chunk in text_chunks
        )
        document.status = DocumentStatus.CHUNKED.value
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        raise

    return _chunking_summary(db, document)


@router.post(
    "/{document_id}/embed",
    response_model=EmbeddingResponse,
)
def embed_document(
    document_id: UUID,
    tenant_id: UUID = Query(...),
    db: Session = Depends(get_db),
    provider: EmbeddingProvider = Depends(get_embedding_provider),
) -> EmbeddingResponse:
    if provider.dimension != EMBEDDING_DIMENSION:
        raise RuntimeError(
            f"Configured pgvector schema requires {EMBEDDING_DIMENSION}-dimension embeddings."
        )

    document = _find_document(db, document_id, tenant_id, lock=True)
    chunks = db.scalars(
        select(DocumentChunk)
        .where(DocumentChunk.document_id == document.id)
        .order_by(DocumentChunk.chunk_index)
    ).all()

    if document.status == DocumentStatus.EMBEDDED.value and all(
        chunk.embedding is not None
        and chunk.embedding_model == provider.model_name
        for chunk in chunks
    ):
        return _embedding_summary(db, document, provider)

    can_retry_failed_embedding = (
        document.status == DocumentStatus.FAILED.value and bool(chunks)
    )
    if document.status not in {
        DocumentStatus.CHUNKED.value,
        DocumentStatus.EMBEDDED.value,
    } and not can_retry_failed_embedding:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Create document chunks before generating embeddings.",
        )

    if chunks:
        document.status = DocumentStatus.EMBEDDING.value
        vectors = provider.embed_documents([chunk.text for chunk in chunks])
        if len(vectors) != len(chunks):
            raise RuntimeError("Embedding provider returned an unexpected result count.")

        for chunk, vector in zip(chunks, vectors, strict=True):
            if len(vector) != EMBEDDING_DIMENSION:
                raise RuntimeError(
                    f"Embedding provider must return vectors with {EMBEDDING_DIMENSION} values."
                )
            chunk.embedding = vector
            chunk.embedding_model = provider.model_name

    document.status = DocumentStatus.EMBEDDED.value
    try:
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        raise

    return _embedding_summary(db, document, provider)


@router.get(
    "/{document_id}/chunks",
    response_model=list[DocumentChunkResponse],
)
def get_document_chunks(
    document_id: UUID,
    tenant_id: UUID = Query(...),
    db: Session = Depends(get_db),
) -> list[DocumentChunk]:
    document = _find_document(db, document_id, tenant_id)
    if document.status != DocumentStatus.CHUNKED.value:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Document chunks have not been created.",
        )

    return db.scalars(
        select(DocumentChunk)
        .where(DocumentChunk.document_id == document.id)
        .order_by(DocumentChunk.chunk_index)
    ).all()
