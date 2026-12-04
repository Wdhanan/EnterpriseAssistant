import argparse
import json
from pathlib import Path
from typing import Sequence
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from knowledge_ai.evaluation import (
    EvaluationCase,
    RankingMetrics,
    evaluate_ranking,
    load_evaluation_cases,
    mean_metrics,
)
from knowledge_ai.schemas import SearchRequest, SearchResponse


def _search(
    base_url: str,
    case: EvaluationCase,
    limit: int,
    timeout: float,
) -> SearchResponse:
    payload = SearchRequest(
        tenant_id=case.tenant_id,
        query=case.query,
        limit=limit,
    ).model_dump_json().encode("utf-8")
    request = Request(
        f"{base_url.rstrip('/')}/api/v1/search",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urlopen(request, timeout=timeout) as response:
            result = SearchResponse.model_validate_json(response.read())
    except HTTPError as exc:
        error_body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(
            f"Search API returned HTTP {exc.code}: {error_body}"
        ) from exc

    if result.tenant_id != case.tenant_id:
        raise RuntimeError(
            f"Search API returned tenant {result.tenant_id} "
            f"for evaluation case {case.id}."
        )
    return result


def _metric_dict(metrics: RankingMetrics) -> dict[str, float]:
    return {
        "recall_at_k": metrics.recall_at_k,
        "mrr_at_k": metrics.mrr_at_k,
        "ndcg_at_k": metrics.ndcg_at_k,
    }


def _parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Evaluate the live hybrid-search API against labeled chunks."
    )
    parser.add_argument(
        "--dataset",
        type=Path,
        required=True,
        help="Path to a JSON dataset of evaluation cases.",
    )
    parser.add_argument(
        "--base-url",
        default="http://127.0.0.1:8000",
        help="Base URL of the FastAPI service.",
    )
    parser.add_argument(
        "--k",
        type=int,
        choices=range(1, 21),
        default=5,
        help="Ranking cutoff from 1 to 20 (default: 5).",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=60.0,
        help="Per-query HTTP timeout in seconds (default: 60).",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = _parse_args(argv)
    cases = load_evaluation_cases(args.dataset)
    case_results: list[dict[str, object]] = []
    case_metrics: list[RankingMetrics] = []
    model_names: set[str] = set()

    for case in cases:
        response = _search(args.base_url, case, args.k, args.timeout)
        model_names.add(response.model_name)
        ranked_chunks = [
            (result.document_id, result.chunk_index)
            for result in response.results
        ]
        metrics = evaluate_ranking(case, ranked_chunks, args.k)
        case_metrics.append(metrics)
        case_results.append(
            {
                "id": case.id,
                "model_name": response.model_name,
                "result_count": len(response.results),
                **_metric_dict(metrics),
            }
        )

    report = {
        "dataset": str(args.dataset),
        "k": args.k,
        "case_count": len(cases),
        "embedding_models": sorted(model_names),
        "mean": _metric_dict(mean_metrics(case_metrics)),
        "cases": case_results,
    }
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
