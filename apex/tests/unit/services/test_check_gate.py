from uuid import uuid4

import pytest

from apex.services.check_gate import GateThresholds, evaluate_gate
from apex.services.evaluation_catalog_service import CompareRow

A, B, C = uuid4(), uuid4(), uuid4()


def row(saved, baseline, new):
    return CompareRow(saved_conversation_id=saved, label=str(saved)[:4], baseline=baseline, new=new)


@pytest.mark.parametrize(
    "rows, thresholds, passed, delta, regressed, reason",
    [
        ([row(A, 4.0, 4.0), row(B, 3.0, 3.5)], GateThresholds(), True, 0.25, [], None),
        ([row(A, 4.0, 3.8)], GateThresholds(), True, -0.2, [], None),
        ([row(A, 4.0, 3.7)], GateThresholds(), True, -0.3, [], None),  # the limit itself passes
        ([row(A, 4.0, 3.6)], GateThresholds(), False, -0.4, [A], "dropped by 0.40"),
        ([row(A, 4.0, 3.0), row(B, 3.0, 5.0)], GateThresholds(), True, 0.5, [A], None),
        (
            [row(A, 4.0, 3.0), row(B, 3.0, 5.0)],
            GateThresholds(max_regressed_items=0),
            False,
            0.5,
            [A],
            "1 items regressed",
        ),
        ([row(A, 4.0, 4.0)], GateThresholds(min_score=4.5), False, 0.0, [], "below the minimum"),
        ([row(A, 4.0, 4.0)], GateThresholds(min_score=4.0), True, 0.0, [], None),
        ([row(A, 4.0, 4.0), row(B, 4.0, None)], GateThresholds(), False, 0.0, [B], "cannot be compared"),
        ([row(A, 4.0, 4.0), row(B, None, 4.0)], GateThresholds(), False, 0.0, [], "cannot be compared"),
        ([row(A, None, 4.0)], GateThresholds(), False, None, [], "No item has both"),
        ([], GateThresholds(), False, None, [], "No item has both"),
        ([row(A, 3.0, 3.0)], GateThresholds(max_drop=0.0), True, 0.0, [], None),
        ([row(A, 3.0, 2.99)], GateThresholds(max_drop=0.0), False, -0.01, [A], "dropped"),
    ],
)
def test_evaluate_gate(rows, thresholds, passed, delta, regressed, reason):
    result = evaluate_gate(rows, thresholds)
    assert result.passed is passed
    assert result.delta == delta
    assert list(result.regressed) == regressed
    if reason is None:
        assert result.reasons == ()
    else:
        assert any(reason in r for r in result.reasons)


@pytest.mark.parametrize(
    "rows, errored",
    [
        ([row(A, 4.0, 4.0), row(B, 4.0, None)], [B]),
        ([row(A, 4.0, 4.0), row(B, None, 4.0)], [B]),
        ([row(A, None, None), row(B, 4.0, 4.0)], [A]),
        ([row(A, 4.0, 4.0)], []),
    ],
)
def test_errored_items_are_reported(rows, errored):
    result = evaluate_gate(rows, GateThresholds())
    assert list(result.errored_items) == errored
    assert result.passed is (not errored)


def test_all_reasons_are_reported():
    result = evaluate_gate(
        [row(A, 4.0, 2.0)], GateThresholds(max_drop=0.3, min_score=3.0, max_regressed_items=0)
    )
    assert not result.passed
    assert len(result.reasons) == 3
    assert (result.baseline_overall, result.new_overall) == (4.0, 2.0)
