import math
import re
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import func, literal_column, select
from sqlalchemy.orm import Session

from knowledge_ai.embedding_config import EMBEDDING_DIMENSION
from knowledge_ai.models import Document, DocumentChunk, DocumentStatus
from knowledge_ai.schemas import SearchRequest
from knowledge_ai.services.embeddings import EmbeddingProvider

RRF_CONSTANT = 60
MAX_CANDIDATE_COUNT = 80
CANDIDATE_MULTIPLIER = 4
MAX_LEXICAL_QUERY_TERMS = 32
SIMPLE_TEXT_SEARCH_CONFIG = literal_column("'simple'::regconfig")
GERMAN_STOP_WORDS = frozenset(
    {
        "aber",
        "alle",
        "als",
        "also",
        "am",
        "an",
        "auch",
        "auf",
        "aus",
        "bei",
        "bin",
        "bis",
        "bitte",
        "das",
        "dass",
        "dem",
        "den",
        "der",
        "des",
        "die",
        "dies",
        "diese",
        "dieser",
        "doch",
        "durch",
        "ein",
        "eine",
        "einem",
        "einen",
        "einer",
        "eines",
        "er",
        "es",
        "für",
        "fuer",
        "hat",
        "haben",
        "ich",
        "im",
        "in",
        "ist",
        "kann",
        "können",
        "koennen",
        "mein",
        "mit",
        "muss",
        "müssen",
        "muessen",
        "nach",
        "nicht",
        "oder",
        "sein",
        "sind",
        "soll",
        "sollen",
        "um",
        "und",
        "uns",
        "unter",
        "vom",
        "von",
        "vor",
        "was",
        "wenn",
        "wer",
        "wie",
        "wird",
        "wir",
        "zu",
        "zum",
    }
)
GERMAN_ASCII_TRANSLATION = str.maketrans(
    {
        "ä": "ae",
        "ö": "oe",
        "ü": "ue",
        "ß": "ss",
    }
)


@dataclass(frozen=True, slots=True)
class SearchCandidate:
    document_id: UUID
    chunk_index: int
    original_filename: str
    text: str
    source_pages: list[int]
    document_sha256: str | None = None


@dataclass(frozen=True, slots=True)
class FusedSearchHit:
    candidate: SearchCandidate
    score: float
    vector_rank: int | None
    lexical_rank: int | None


@dataclass(slots=True)
class _FusionState:
    candidate: SearchCandidate
    score: float = 0.0
    vector_rank: int | None = None
    lexical_rank: int | None = None


def _candidate_identity(candidate: SearchCandidate) -> tuple[str, str, int]:
    if candidate.document_sha256 is not None:
        return ("sha256", candidate.document_sha256, candidate.chunk_index)
    return ("document", str(candidate.document_id), candidate.chunk_index)


def reciprocal_rank_fusion(
    vector_candidates: list[SearchCandidate],
    lexical_candidates: list[SearchCandidate],
    limit: int,
) -> list[FusedSearchHit]:
    if limit < 1:
        raise ValueError("Search result limit must be at least one.")

    fused: dict[tuple[str, str, int], _FusionState] = {}
    for candidates, rank_type in (
        (vector_candidates, "vector"),
        (lexical_candidates, "lexical"),
    ):
        unique_candidates: list[SearchCandidate] = []
        seen: set[tuple[str, str, int]] = set()
        for candidate in candidates:
            identity = _candidate_identity(candidate)
            if identity not in seen:
                seen.add(identity)
                unique_candidates.append(candidate)

        for rank, candidate in enumerate(unique_candidates, start=1):
            key = _candidate_identity(candidate)
            state = fused.get(key)
            if state is None:
                state = _FusionState(candidate=candidate)
                fused[key] = state

            state.score += 1 / (RRF_CONSTANT + rank)
            if rank_type == "vector":
                state.vector_rank = rank
            else:
                state.lexical_rank = rank

    hits = [
        FusedSearchHit(
            candidate=state.candidate,
            score=state.score,
            vector_rank=state.vector_rank,
            lexical_rank=state.lexical_rank,
        )
        for state in fused.values()
    ]
    hits.sort(
        key=lambda hit: (
            -hit.score,
            str(hit.candidate.document_id),
            hit.candidate.chunk_index,
        )
    )
    return hits[:limit]


def _candidates_from_rows(
    rows: list[tuple[DocumentChunk, str, str]],
) -> list[SearchCandidate]:
    return [
        SearchCandidate(
            document_id=chunk.document_id,
            chunk_index=chunk.chunk_index,
            original_filename=filename,
            text=chunk.text,
            source_pages=chunk.source_pages,
            document_sha256=document_sha256,
        )
        for chunk, filename, document_sha256 in rows
    ]


def _build_lexical_query(query: str) -> str | None:
    normalized_query = query.casefold().translate(GERMAN_ASCII_TRANSLATION)
    terms = [
        term
        for term in dict.fromkeys(re.findall(r"[^\W_]+", normalized_query))
        if len(term) >= 4 and term not in GERMAN_STOP_WORDS
    ][:MAX_LEXICAL_QUERY_TERMS]
    if not terms:
        return None
    return " | ".join(f"{term}:*" for term in terms)


def hybrid_search(
    db: Session,
    request: SearchRequest,
    provider: EmbeddingProvider,
) -> list[FusedSearchHit]:
    if provider.dimension != EMBEDDING_DIMENSION:
        raise RuntimeError(
            f"Configured pgvector schema requires {EMBEDDING_DIMENSION}-dimension embeddings."
        )

    query_vector = provider.embed_query(request.query)
    if len(query_vector) != EMBEDDING_DIMENSION or any(
        not math.isfinite(value) for value in query_vector
    ):
        raise RuntimeError(
            f"Query embedding must contain {EMBEDDING_DIMENSION} finite values."
        )

    candidate_count = min(
        request.limit * CANDIDATE_MULTIPLIER,
        MAX_CANDIDATE_COUNT,
    )
    shared_filters = (
        Document.tenant_id == request.tenant_id,
        Document.status == DocumentStatus.EMBEDDED.value,
        DocumentChunk.embedding_model == provider.model_name,
        DocumentChunk.embedding.is_not(None),
    )

    vector_distance = DocumentChunk.embedding.cosine_distance(query_vector)
    vector_rows = db.execute(
        select(DocumentChunk, Document.original_filename, Document.sha256)
        .join(Document, Document.id == DocumentChunk.document_id)
        .where(*shared_filters)
        .order_by(vector_distance)
        .limit(candidate_count)
    ).all()

    document_vector = func.to_tsvector(
        SIMPLE_TEXT_SEARCH_CONFIG,
        DocumentChunk.text,
    )
    lexical_query = _build_lexical_query(request.query)
    text_query = (
        func.to_tsquery(SIMPLE_TEXT_SEARCH_CONFIG, lexical_query)
        if lexical_query is not None
        else func.websearch_to_tsquery(SIMPLE_TEXT_SEARCH_CONFIG, request.query)
    )
    lexical_rank = func.ts_rank_cd(document_vector, text_query)
    lexical_rows = db.execute(
        select(DocumentChunk, Document.original_filename, Document.sha256)
        .join(Document, Document.id == DocumentChunk.document_id)
        .where(
            *shared_filters,
            document_vector.op("@@")(text_query),
        )
        .order_by(lexical_rank.desc())
        .limit(candidate_count)
    ).all()

    return reciprocal_rank_fusion(
        _candidates_from_rows(vector_rows),
        _candidates_from_rows(lexical_rows),
        request.limit,
    )
