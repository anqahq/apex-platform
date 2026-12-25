from uuid import uuid4

from apex.services.evaluation_catalog_service import (
    CompareRow,
    aggregate_trends,
    overall_scores,
    row_delta,
)


def test_aggregate_trends_means_per_date_and_agent():
    agent = uuid4()
    rows = [
        {"date": "2025-01-01", "agent_id": agent, "agent_name": "A", "scores": {"x": 2, "y": 4}},
        {"date": "2025-01-01", "agent_id": agent, "agent_name": "A", "scores": {"x": 5}},
        {"date": "2025-01-02", "agent_id": agent, "agent_name": "A", "scores": {}},
    ]
    assert aggregate_trends(rows) == [
        {"date": "2025-01-01", "agent_id": agent, "agent_name": "A", "avg_score": 4.0, "score_count": 2}
    ]


def test_overall_scores_only_counts_rows_with_both_scores():
    rows = [
        CompareRow(uuid4(), "a", 2.0, 4.0),
        CompareRow(uuid4(), "b", None, 5.0),
    ]
    assert overall_scores(rows) == (2.0, 4.0, 2.0)
    assert row_delta(rows[1]) is None
    assert overall_scores([rows[1]]) == (None, None, None)


def test_overall_scores_average_the_rounded_per_item_values():
    rows = [CompareRow(uuid4(), "a", 0.0051, 1.0), CompareRow(uuid4(), "b", 0.0, 1.0)]
    assert overall_scores(rows) == (0.01, 1.0, 0.99)
