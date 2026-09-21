import re
import shutil
from pathlib import Path

import pytest

import batch_classify
import common
import package

ROOT = Path(__file__).resolve().parent.parent
FIXTURES = ROOT / "tests" / "fixtures"

# PLAN §5의 (text_col, context_cols, threshold, 질문 key → 라벨)
EXPECTED = {
    "product_taxonomy": ("description", ["title"], 0.75, {
        "category": ["electronics", "apparel", "home", "beauty", "sports", "toys", "grocery", "other"]}),
    "ticket_tagging": ("body", ["subject"], 0.7, {
        "category": ["billing", "technical", "account", "shipping", "feature_request", "complaint", "other"],
        "urgency": 4}),
    "sentiment_3": ("text", [], 0.8, {"sentiment": ["positive", "neutral", "negative", "mixed", "other"]}),
    "lead_qualify": ("notes", ["company", "title"], 0.8, {
        "fit": ["qualified", "nurture", "disqualified", "other"]}),
    "content_topic": ("text", ["title"], 0.7, {
        "topic": ["tech", "business", "politics", "sports", "health", "science", "entertainment",
                  "lifestyle", "education", "finance", "travel", "other"]}),
}


@pytest.mark.parametrize("name", sorted(EXPECTED))
def test_shipped_config_matches_the_plan(name):
    config = common.load_config(ROOT / "configs" / f"{name}.json")
    text_col, context_cols, threshold, questions = EXPECTED[name]
    assert (config["job_type"], config["text_col"], config["context_cols"], config["review_threshold"]) == (
        name, text_col, context_cols, threshold,
    )
    shapes = {
        q["key"]: list(q["criteria"]) if q["type"] == "choice" else len(q["criteria"]) for q in config["questions"]
    }
    assert shapes == questions


def test_no_config_is_missing_from_the_expectations():
    assert sorted(p.stem for p in (ROOT / "configs").glob("*.json")) == sorted(EXPECTED)


def test_sentiment_config_states_the_sarcasm_and_resolved_complaint_rules():
    text = (ROOT / "configs" / "sentiment_3.json").read_text(encoding="utf-8")
    assert "Sarcasm counts as negative. A complaint with a resolved ending is mixed." in text


def test_unfilled_placeholder_stops_the_run(tmp_path):
    out = tmp_path / "output.csv"
    with pytest.raises(SystemExit, match="placeholder"):
        batch_classify.main(
            ["--input", str(FIXTURES / "sample_input.csv"), "--config", str(ROOT / "configs" / "lead_qualify.json"),
             "--out", str(out), "--dry-run"]
        )
    assert not out.exists()


def test_reply_placeholders_are_the_ones_the_plan_names():
    found = {p.name: set(re.findall(r"\{(\w+)\}", p.read_text(encoding="utf-8"))) for p in (ROOT / "replies").glob("*.md")}
    assert found == {
        "1_inquiry.md": set(),
        "2_sample_delivered.md": {"accuracy", "threshold", "one_diagnosis_line", "total"},
        "3_taxonomy_question.md": {"example", "a", "b"},
        "4_delivered.md": {"total", "reviewed", "reviewed_pct"},
        "5_recurring_upsell.md": {"price"},
    }


def test_no_review_package_keeps_the_flags_visible(tmp_path):
    job = tmp_path / "2026-09-21_sample"
    job.mkdir()
    shutil.copy(FIXTURES / "sample_config.json", job / "config.json")
    shutil.copy(FIXTURES / "sample_output.csv", job / "output.csv")
    package.main(["--job", str(job), "--no-review"])
    final = common.read_csv(job / "final.csv")
    assert {row["reviewed"] for row in final} == {"0"}
    assert "- Manually reviewed: 0 rows (0.0%)" in (job / "report.md").read_text(encoding="utf-8")
    assert (job / "deliver.zip").exists()
