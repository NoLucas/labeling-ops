import pytest

import common
import scoring


def single_config():
    return common.normalize_config({"questions": [{"key": "t", "criteria": {"a": "A", "b": "B"}}], "text_col": "text"})


def ensemble_config():
    questions = [
        {"key": "t", "criteria": {"a": "A", "b": "B"}},
        {"key": "t2", "criteria": {"b": "B again", "a": "A again"}},
        {"key": "urgency", "type": "score", "criteria": ["low", "high"]},
        {"key": "tone", "criteria": {"calm": "Calm", "angry": "Angry"}},
    ]
    return common.normalize_config({"questions": questions, "text_col": "text"})


def row(rid, label, confidence, needs_review=0):
    return {"id": rid, "label": label, "confidence": confidence, "needs_review": needs_review}


def test_only_questions_with_the_primary_label_set_are_ensemble_members():
    assert scoring.ensemble_members(single_config()) == [("label", "confidence")]
    assert scoring.ensemble_members(ensemble_config()) == [("t_label", "t_confidence"), ("t2_label", "t2_confidence")]


def test_review_order_is_failed_then_disagreeing_then_least_confident():
    members = scoring.ensemble_members(ensemble_config())
    rows = [
        {"t_label": "a", "t_confidence": "0.99", "t2_label": "a", "t2_confidence": "0.60"},
        {"t_label": "a", "t_confidence": "0.99", "t2_label": "b", "t2_confidence": "0.99"},
        {"t_label": "other", "t_confidence": "0.99", "t2_label": "other", "t2_confidence": "0.99"},
        {"t_label": "b", "t_confidence": "0.95", "t2_label": "b", "t2_confidence": "0.97"},
    ]
    assert [scoring.review_priority(r, members) for r in rows] == [0.60, -1.0, -2.0, 0.95]
    assert scoring.review_set(rows, members, budget=0.5) == {2, 1}


def test_escaped_counts_wrong_rows_the_review_budget_did_not_reach():
    rows = [row(f"r{i}", "a", "0.990") for i in range(18)] + [row("r18", "a", "0.400", 1), row("r19", "a", "0.300", 1)]
    truth = {f"r{i}": "a" for i in range(20)} | {"r0": "b", "r19": "b"}
    result = scoring.score(rows, truth, single_config())
    assert (result["accuracy"], result["escaped_rows"], result["escaped_at_10"]) == (90.0, 1, 5.0)
    assert (result["review_share_at_threshold"], result["auto_accuracy_at_threshold"]) == (10.0, 94.44)
    assert result["confusions"] == [{"truth": "b", "label": "a", "rows": 2}]


def test_paired_comparison_counts_fixed_and_broken_rows():
    truth = {f"r{i}": "a" for i in range(10)}
    baseline = [row(f"r{i}", "b" if i < 6 else "a", "0.9") for i in range(10)]
    rows = [row(f"r{i}", "b" if i == 9 else "a", "0.9") for i in range(10)]
    versus = scoring.score(rows, truth, single_config(), baseline_rows=baseline)["vs_baseline"]
    assert versus == {"fixed": 6, "broke": 1, "sign_test_p": 0.125}


@pytest.mark.parametrize(("fixed", "broke", "p"), [(0, 0, 1.0), (5, 5, 1.0), (10, 0, 0.002), (0, 10, 0.002), (30, 10, 0.0022)])
def test_sign_test(fixed, broke, p):
    assert scoring.sign_test_p(fixed, broke) == pytest.approx(p, abs=0.0002)


def test_threshold_sweep_trades_review_volume_for_escaped_errors():
    import threshold_sweep

    rows = [
        row("r1", "a", "0.990"), row("r2", "a", "0.930"), row("r3", "a", "0.800"),
        row("r4", "other", "0.990"), row("r5", "", ""), row("r6", "a", "0.990"),
    ]
    truth = {"r1": "a", "r2": "b", "r3": "b", "r4": "a", "r5": "a"}
    assert threshold_sweep.sweep(rows, truth, thresholds=[0.75, 0.90, 0.95]) == [
        {"threshold": 0.75, "review_pct": 40.0, "auto_accuracy": 33.3, "escaped_pct": 40.0},
        {"threshold": 0.90, "review_pct": 60.0, "auto_accuracy": 50.0, "escaped_pct": 20.0},
        {"threshold": 0.95, "review_pct": 80.0, "auto_accuracy": 100.0, "escaped_pct": 0.0},
    ]
