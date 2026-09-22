import json
import shutil
from pathlib import Path

import pytest

import ai_review
import batch_classify
import common
import package
from ai_review import Verdict

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def test_rubric_lists_every_label_and_the_instructions():
    config = common.load_config(FIXTURES / "sample_config.json")
    text = ai_review.rubric(config)
    assert 'Question "category"' in text
    assert "Which product category does this listing belong to" in text
    assert "- toys: Toys, games and puzzles for children" in text
    assert text.count("\n- ") == 5


def test_schema_forces_a_listed_label_per_choice_question():
    config = common.normalize_config(
        {"questions": [{"key": "c", "criteria": {"a": "A"}}, {"key": "u", "type": "score", "criteria": ["lo", "hi"]}],
         "text_col": "text"}
    )
    s = ai_review.schema(config)
    assert s["properties"]["c"]["enum"] == ["a", "other"]
    assert "u" not in s["properties"]
    assert s["required"] == ["c", "reason"]


def test_row_prompt_carries_state_and_the_first_answer():
    config = common.load_config(FIXTURES / "sample_config.json")
    row = common.read_csv(FIXTURES / "sample_output.csv")[14]
    prompt = ai_review.row_prompt(row, config)
    assert '"title": "Electric Kettle"' in prompt and '"brand": "Brightside"' in prompt
    assert '"label": "electronics"' in prompt and '"home": 0.4' in prompt


def test_review_rows_replaces_labels_and_marks_changes():
    config = common.load_config(FIXTURES / "sample_config.json")
    rows = [
        {"id": "1", "text": "kettle", "label": "electronics", "probs_json": "{}"},
        {"id": "2", "text": "cable", "label": "electronics", "probs_json": "{}"},
    ]
    verdicts = {"1": Verdict({"category": "home"}, "kitchen appliance"), "2": Verdict({"category": "electronics"}, "cable")}
    out = ai_review.review_rows(rows, config, lambda r: verdicts[r["id"]], workers=2)
    assert [(r["label"], r["reviewer_changed"], r["reviewer_reason"]) for r in out] == [
        ("home", 1, "kitchen appliance"), ("electronics", 0, "cable"),
    ]


def test_a_failing_row_keeps_the_first_label_and_records_the_error():
    config = common.load_config(FIXTURES / "sample_config.json")
    rows = [{"id": "1", "text": "x", "label": "home", "probs_json": "{}"}]

    def reviewer(row):
        raise RuntimeError("unexpected stop_reason max_tokens")

    (out,) = ai_review.review_rows(rows, config, reviewer, workers=1)
    assert (out["label"], out["reviewer_changed"], out["reviewer_reason"]) == ("home", 0, "error: unexpected stop_reason max_tokens")


def test_several_questions_keep_label_in_step_with_the_primary_column():
    config = common.normalize_config(
        {"questions": [{"key": "c", "criteria": {"a": "A"}}, {"key": "u", "type": "score", "criteria": ["lo", "hi"]}],
         "text_col": "text"}
    )
    rows = [{"text": "x", "label": "other", "c_label": "other", "u_label": "1", "probs_json": "{}"}]
    (out,) = ai_review.review_rows(rows, config, lambda r: Verdict({"c": "a"}, "fits a"), workers=1)
    assert (out["label"], out["c_label"], out["u_label"], out["reviewer_changed"]) == ("a", "a", "1", 1)


def test_examples_are_loaded_and_written_into_the_rubric(tmp_path):
    config = common.load_config(FIXTURES / "sample_config.json")
    path = tmp_path / "examples.csv"
    common.write_csv(path, [
        {"title": "Kettle", "description": "1.7L kettle", "label": "home"},
        {"title": "Blank", "description": "", "label": "home"},
        {"title": "No label", "description": "something", "label": ""},
    ], ["title", "description", "label"])
    examples = ai_review.load_examples(path, config)
    assert [labels for _, labels in examples] == [{"category": "home"}]
    text = ai_review.rubric(config, examples)
    assert "Rows the customer labeled by hand" in text
    assert '{"description": "1.7L kettle", "title": "Kettle", "brand": ""} -> {"category": "home"}' in text


def test_ai_reviewed_job_packages_with_the_model_named_in_the_report(tmp_path, monkeypatch):
    job = tmp_path / "2026-09-22_acme"
    job.mkdir()
    shutil.copy(FIXTURES / "sample_input.csv", job / "input.csv")
    shutil.copy(FIXTURES / "sample_config.json", job / "config.json")
    batch_classify.main(["--input", str(job / "input.csv"), "--config", str(job / "config.json"),
                         "--out", str(job / "output.csv"), "--dry-run"])
    calls = []

    def fake_reviewer(config, model, examples=()):
        def review(row):
            calls.append(row["id"])
            return Verdict({"category": "home" if row["title"] == "Electric Kettle" else (row["label"] or "other")}, "r")
        return review, lambda: 0.0123

    monkeypatch.setattr(ai_review, "claude_reviewer", fake_reviewer)
    ai_review.main(["--job", str(job)])
    assert len(calls) == 20
    review = common.read_csv(job / "output_review.csv")
    assert sum(r["reviewer_changed"] == "1" for r in review) == 2
    with pytest.raises(SystemExit, match="already reviewed"):
        ai_review.main(["--job", str(job)])

    package.main(["--job", str(job), "--reviewer", "ai"])
    final = common.read_csv(job / "final.csv")
    assert (final[14]["label"], final[14]["reviewed"]) == ("home", "1")
    assert "reviewer_reason" not in final[0]
    report = (job / "report.md").read_text(encoding="utf-8")
    assert "- Reviewed by a second model: 20 rows (33.3%)" in report
    assert "re-judged by a second, independent model" in report and "{" not in report
