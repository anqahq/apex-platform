import pytest

from apex.rag import reciprocal_rank_fusion


def test_scores_use_rank_and_k():
    out = dict(reciprocal_rank_fusion([["a", "b"]], k=60))
    assert out["a"] == pytest.approx(1 / 61)
    assert out["b"] == pytest.approx(1 / 62)


def test_item_in_both_lists_beats_single_list_leader():
    out = reciprocal_rank_fusion([["a", "b", "c"], ["c", "d"]])
    assert [i for i, _ in out][0] == "c"
    assert dict(out)["c"] == pytest.approx(1 / 63 + 1 / 61)


def test_ties_keep_first_seen_order_and_duplicates_count_once():
    out = reciprocal_rank_fusion([["a", "a"], ["b"]])
    assert [i for i, _ in out] == ["a", "b"]
    assert dict(out)["a"] == pytest.approx(1 / 61)


def test_empty_inputs():
    assert reciprocal_rank_fusion([]) == []
    assert reciprocal_rank_fusion([[], []]) == []
