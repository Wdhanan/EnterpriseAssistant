from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from knowledge_ai.database import get_db
from knowledge_ai.schemas import (
    AnswerRequest,
    AnswerResponse,
    AnswerSourceResponse,
    SearchRequest,
)
from knowledge_ai.services.chat import (
    ChatProvider,
    ChatProviderError,
    ChatProviderNotConfigured,
    ChatSource,
    get_chat_provider,
)
from knowledge_ai.services.embeddings import (
    EmbeddingProvider,
    get_embedding_provider,
)
from knowledge_ai.services.hybrid_search import hybrid_search

router = APIRouter(prefix="/api/v1/answers", tags=["answers"])
NO_SOURCES_ANSWER = "In den indexierten Dokumenten wurden keine passenden Quellen gefunden."


@router.post("", response_model=AnswerResponse)
def answer_question(
    request: AnswerRequest,
    db: Session = Depends(get_db),
    embedding_provider: EmbeddingProvider = Depends(get_embedding_provider),
    chat_provider: ChatProvider = Depends(get_chat_provider),
) -> AnswerResponse:
    hits = hybrid_search(
        db,
        SearchRequest(
            tenant_id=request.tenant_id,
            query=request.question,
            limit=request.limit,
        ),
        embedding_provider,
    )
    sources = [
        AnswerSourceResponse(
            citation_id=index,
            document_id=hit.candidate.document_id,
            original_filename=hit.candidate.original_filename,
            chunk_index=hit.candidate.chunk_index,
            text=hit.candidate.text,
            source_pages=hit.candidate.source_pages,
        )
        for index, hit in enumerate(hits, start=1)
    ]

    if not sources:
        return AnswerResponse(
            tenant_id=request.tenant_id,
            model_name=chat_provider.model_name,
            answer=NO_SOURCES_ANSWER,
            sources=[],
        )

    chat_sources = [
        ChatSource(
            citation_id=source.citation_id,
            original_filename=source.original_filename,
            source_pages=tuple(source.source_pages),
            text=source.text,
        )
        for source in sources
    ]
    try:
        answer = chat_provider.generate_answer(request.question, chat_sources)
    except ChatProviderNotConfigured as error:
        raise HTTPException(status_code=503, detail=str(error)) from error
    except ChatProviderError as error:
        raise HTTPException(status_code=502, detail=str(error)) from error

    return AnswerResponse(
        tenant_id=request.tenant_id,
        model_name=chat_provider.model_name,
        answer=answer,
        sources=sources,
    )
