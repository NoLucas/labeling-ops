import json
import subprocess
import sys
from pathlib import Path

import batch_classify
import common
from batch_classify import Answer

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "tests" / "fixtures"


def run_dry(tmp_path, *extra):
    out = tmp_path / "output.csv"
    result = subprocess.run(
        [
            sys.executable, str(ROOT / "tools" / "batch_classify.py"),
            "--input", str(FIXTURES / "sample_input.csv"),
            "--config", str(FIXTURES / "sample_config.json"),
            "--out", str(out), "--dry-run", *extra,
        ],
        capture_output=True, text=True, check=True,
    )
    return out, result


def test_dry_run_reproduces_the_fixture_output(tmp_path):
    out, _ = run_dry(tmp_path)
    assert out.read_bytes() == (FIXTURES / "sample_output.csv").read_bytes()


def test_dry_run_review_file_holds_only_flagged_rows_with_their_row_number(tmp_path):
    out, _ = run_dry(tmp_path)
    review = common.read_csv(tmp_path / "output_review.csv")
    output = common.read_csv(out)
    assert [r["row"] for r in review] == [str(i) for i, r in enumerate(output, 1) if r["needs_review"] == "1"]
    assert review[-1]["row"] == "60" and review[-1]["note"] == "empty"
    assert len(review) == 20


def test_summary_goes_to_stdout_and_progress_to_stderr(tmp_path):
    _, result = run_dry(tmp_path)
    assert result.stdout.splitlines()[0] == "rows: 60"
    assert "auto-confirmed: 40 (66.7%)" in result.stdout
    assert "60/60" in result.stderr and "60/60" not in result.stdout


def test_limit_keeps_the_first_rows(tmp_path):
    out, _ = run_dry(tmp_path, "--limit", "5")
    assert [r["id"] for r in common.read_csv(out)] == ["P001", "P002", "P003", "P004", "P005"]


def two_question_config():
    return common.normalize_config(
        {
            "questions": [
                {"key": "category", "criteria": {"billing": "Money", "other": "Else"}},
                {"key": "urgency", "type": "score", "criteria": ["Can wait", "Today"]},
            ],
            "text_col": "body",
            "review_threshold": 0.7,
        }
    )


def test_one_low_confidence_answer_flags_the_whole_row():
    answers = {
        "category": Answer("billing", 0.95, {"billing": 0.95, "other": 0.05}),
        "urgency": Answer("1", 0.6, {"0": 0.4, "1": 0.6}),
    }
    columns = batch_classify.result_columns(answers, two_question_config())
    assert columns == {
        "label": "billing",
        "confidence": "0.950",
        "needs_review": 1,
        "note": "",
        "category_label": "billing",
        "category_confidence": "0.950",
        "urgency_label": "1",
        "urgency_confidence": "0.600",
        "probs_json": json.dumps({"category": {"billing": 0.95, "other": 0.05}, "urgency": {"0": 0.4, "1": 0.6}}),
    }


def test_confident_other_is_still_flagged():
    answers = {
        "category": Answer("other", 0.99, {"billing": 0.01, "other": 0.99}),
        "urgency": Answer("0", 0.9, {"0": 0.9, "1": 0.1}),
    }
    assert batch_classify.result_columns(answers, two_question_config())["needs_review"] == 1


def test_confident_answers_are_auto_confirmed():
    answers = {
        "category": Answer("billing", 0.9, {"billing": 0.9, "other": 0.1}),
        "urgency": Answer("0", 0.7, {"0": 0.7, "1": 0.3}),
    }
    assert batch_classify.result_columns(answers, two_question_config())["needs_review"] == 0


def test_api_failure_marks_the_row_and_keeps_going():
    config = two_question_config()

    def source(index, row):
        if index == 0:
            raise batch_classify.RowError("timeout")
        return {
            "category": Answer("billing", 0.9, {"billing": 0.9, "other": 0.1}),
            "urgency": Answer("0", 0.9, {"0": 0.9, "1": 0.1}),
        }, 120

    rows, tokens = batch_classify.classify_rows([{"body": "a"}, {"body": "b"}], config, source, workers=2)
    assert (rows[0]["label"], rows[0]["needs_review"], rows[0]["note"]) == ("", 1, "error: timeout")
    assert (rows[1]["label"], rows[1]["needs_review"]) == ("billing", 0)
    assert tokens == 120
