import json
import math
from pathlib import Path
from uuid import uuid4

import pytest
from pydantic import ValidationError

from knowledge_ai.evaluation import (
    EvaluationCase,
    RelevanceJudgment,
    evaluate_ranking,
    load_evaluation_cases,
    mean_metrics,
)


def _case() -> EvaluationCase:
    document_id = uuid4()
    return EvaluationCase(
        id="leave-policy",
        tenant_id=uuid4(),
        query="Who approves annual leave?",
        relevant_chunks=[
            RelevanceJudgment(
                document_id=document_id,
                chunk_index=0,
                relevance=3,
            ),
            RelevanceJudgment(
                document_id=document_id,
                chunk_index=1,
                relevance=1,
            ),
        ],
    )


def test_evaluate_ranking_calculates_recall_mrr_and_ndcg() -> None:
    case = _case()
    high_relevance = case.relevant_chunks[0].reference
    low_relevance = case.relevant_chunks[1].reference
    irrelevant = (uuid4(), 0)

    metrics = evaluate_ranking(
        case,
        [high_relevance, irrelevant, low_relevance],
        k=3,
    )

    ideal_dcg = 7 + 1 / math.log2(3)
    actual_dcg = 7 + 1 / 2
    assert metrics.recall_at_k == 1.0
    assert metrics.mrr_at_k == 1.0
    assert metrics.ndcg_at_k == pytest.approx(actual_dcg / ideal_dcg)


def test_evaluate_ranking_returns_zero_for_no_relevant_results() -> None:
    metrics = evaluate_ranking(_case(), [], k=5)

    assert metrics.recall_at_k == 0.0
    assert metrics.mrr_at_k == 0.0
    assert metrics.ndcg_at_k == 0.0


def test_evaluate_ranking_does_not_count_duplicate_hits_twice() -> None:
    case = _case()
    high_relevance = case.relevant_chunks[0].reference

    metrics = evaluate_ranking(
        case,
        [high_relevance, high_relevance],
        k=2,
    )

    assert metrics.recall_at_k == 0.5


def test_evaluation_cases_reject_duplicate_relevance_labels() -> None:
    document_id = uuid4()
    with pytest.raises(ValidationError, match="labeled only once"):
        EvaluationCase(
            id="duplicate-labels",
            tenant_id=uuid4(),
            query="Which policy applies?",
            relevant_chunks=[
                RelevanceJudgment(document_id=document_id, chunk_index=0),
                RelevanceJudgment(document_id=document_id, chunk_index=0),
            ],
        )


def test_load_evaluation_cases_rejects_duplicate_case_ids(
    tmp_path: Path,
) -> None:
    case = _case().model_dump(mode="json")
    dataset_path = tmp_path / "cases.json"
    dataset_path.write_text(
        json.dumps([case, case]),
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="IDs must be unique"):
        load_evaluation_cases(dataset_path)


def test_example_evaluation_dataset_is_valid() -> None:
    dataset_path = (
        Path(__file__).parents[1]
        / "evaluation"
        / "retrieval_cases.example.json"
    )

    cases = load_evaluation_cases(dataset_path)

    assert len(cases) == 3


def test_mean_metrics_rejects_empty_input() -> None:
    with pytest.raises(ValueError, match="At least one"):
        mean_metrics([])
