from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from knowledge_ai.database import get_db
from knowledge_ai.schemas import SearchRequest, SearchResponse, SearchResultResponse
from knowledge_ai.services.embeddings import (
    EmbeddingProvider,
    get_embedding_provider,
)
from knowledge_ai.services.hybrid_search import hybrid_search

router = APIRouter(prefix="/api/v1/search", tags=["search"])


@router.post("", response_model=SearchResponse)
def search_documents(
    request: SearchRequest,
    db: Session = Depends(get_db),
    provider: EmbeddingProvider = Depends(get_embedding_provider),
) -> SearchResponse:
    hits = hybrid_search(db, request, provider)
    return SearchResponse(
        tenant_id=request.tenant_id,
        model_name=provider.model_name,
        results=[
            SearchResultResponse(
                document_id=hit.candidate.document_id,
                original_filename=hit.candidate.original_filename,
                chunk_index=hit.candidate.chunk_index,
                text=hit.candidate.text,
                source_pages=hit.candidate.source_pages,
                score=hit.score,
                vector_rank=hit.vector_rank,
                lexical_rank=hit.lexical_rank,
            )
            for hit in hits
        ],
    )
