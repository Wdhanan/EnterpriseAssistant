import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import TypeAlias
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, model_validator

ChunkReference: TypeAlias = tuple[UUID, int]


class RelevanceJudgment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document_id: UUID
    chunk_index: int = Field(ge=0)
    relevance: int = Field(default=1, ge=1, le=3)

    @property
    def reference(self) -> ChunkReference:
        return (self.document_id, self.chunk_index)


class EvaluationCase(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    id: str = Field(min_length=1, max_length=128)
    tenant_id: UUID
    query: str = Field(min_length=1, max_length=2_000)
    relevant_chunks: list[RelevanceJudgment] = Field(min_length=1)

    @model_validator(mode="after")
    def relevant_chunks_must_be_unique(self) -> "EvaluationCase":
        references = [judgment.reference for judgment in self.relevant_chunks]
        if len(references) != len(set(references)):
            raise ValueError("A relevant chunk may be labeled only once per case.")
        return self


@dataclass(frozen=True, slots=True)
class RankingMetrics:
    recall_at_k: float
    mrr_at_k: float
    ndcg_at_k: float


def load_evaluation_cases(path: Path) -> list[EvaluationCase]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"Evaluation dataset is not valid JSON: {path}") from exc

    cases = TypeAdapter(list[EvaluationCase]).validate_python(data)
    if not cases:
        raise ValueError("Evaluation dataset must contain at least one case.")
    case_ids = [case.id for case in cases]
    if len(case_ids) != len(set(case_ids)):
        raise ValueError("Evaluation case IDs must be unique.")
    return cases


def evaluate_ranking(
    case: EvaluationCase,
    ranked_chunks: list[ChunkReference],
    k: int,
) -> RankingMetrics:
    if k < 1:
        raise ValueError("Evaluation cutoff k must be at least one.")

    relevance_by_chunk = {
        judgment.reference: judgment.relevance
        for judgment in case.relevant_chunks
    }
    ranked_chunks_at_k = ranked_chunks[:k]
    relevant_ranks: list[int] = []
    seen_chunks: set[ChunkReference] = set()
    dcg = 0.0

    for rank, reference in enumerate(ranked_chunks_at_k, start=1):
        if reference in seen_chunks:
            continue
        seen_chunks.add(reference)
        relevance = relevance_by_chunk.get(reference, 0)
        if relevance:
            relevant_ranks.append(rank)
            dcg += (2**relevance - 1) / math.log2(rank + 1)

    ideal_relevances = sorted(
        (judgment.relevance for judgment in case.relevant_chunks),
        reverse=True,
    )[:k]
    ideal_dcg = sum(
        (2**relevance - 1) / math.log2(rank + 1)
        for rank, relevance in enumerate(ideal_relevances, start=1)
    )

    return RankingMetrics(
        recall_at_k=len(relevant_ranks) / len(case.relevant_chunks),
        mrr_at_k=1 / min(relevant_ranks) if relevant_ranks else 0.0,
        ndcg_at_k=dcg / ideal_dcg if ideal_dcg else 0.0,
    )


def mean_metrics(metrics: list[RankingMetrics]) -> RankingMetrics:
    if not metrics:
        raise ValueError("At least one case metric is required for aggregation.")
    count = len(metrics)
    return RankingMetrics(
        recall_at_k=sum(metric.recall_at_k for metric in metrics) / count,
        mrr_at_k=sum(metric.mrr_at_k for metric in metrics) / count,
        ndcg_at_k=sum(metric.ndcg_at_k for metric in metrics) / count,
    )
