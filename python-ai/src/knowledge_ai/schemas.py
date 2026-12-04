from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from knowledge_ai.models import DocumentStatus


class DocumentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    tenant_id: UUID
    original_filename: str
    content_type: str
    file_size: int
    sha256: str
    status: DocumentStatus
    created_at: datetime


class DocumentPageResponse(BaseModel):
    document_id: UUID
    page_number: int
    text: str
    character_count: int


class ExtractionResponse(BaseModel):
    document_id: UUID
    tenant_id: UUID
    status: DocumentStatus
    page_count: int
    total_characters: int


class DocumentChunkResponse(BaseModel):
    document_id: UUID
    chunk_index: int
    text: str
    source_pages: list[int]
    character_count: int


class ChunkingResponse(BaseModel):
    document_id: UUID
    tenant_id: UUID
    status: DocumentStatus
    chunk_count: int
    total_characters: int


class EmbeddingResponse(BaseModel):
    document_id: UUID
    tenant_id: UUID
    status: DocumentStatus
    embedded_chunk_count: int
    model_name: str
    dimension: int


class SearchRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    tenant_id: UUID
    query: str = Field(min_length=1, max_length=2_000)
    limit: int = Field(default=5, ge=1, le=20)


class SearchResultResponse(BaseModel):
    document_id: UUID
    original_filename: str
    chunk_index: int
    text: str
    source_pages: list[int]
    score: float
    vector_rank: int | None
    lexical_rank: int | None


class SearchResponse(BaseModel):
    tenant_id: UUID
    model_name: str
    results: list[SearchResultResponse]


class AnswerRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    tenant_id: UUID
    question: str = Field(min_length=1, max_length=2_000)
    limit: int = Field(default=5, ge=1, le=10)


class AnswerSourceResponse(BaseModel):
    citation_id: int
    document_id: UUID
    original_filename: str
    chunk_index: int
    text: str
    source_pages: list[int]


class AnswerResponse(BaseModel):
    tenant_id: UUID
    model_name: str
    answer: str
    sources: list[AnswerSourceResponse]
