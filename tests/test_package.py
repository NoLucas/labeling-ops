import json
import shutil
import zipfile
from pathlib import Path

import pytest
from openpyxl import load_workbook

import batch_classify
import common
import package

FIXTURES = Path(__file__).resolve().parent / "fixtures"


@pytest.fixture
def job(tmp_path):
    """dry-run까지 끝난 일감 폴더. 검수자가 15행(Electric Kettle)을 home으로 고쳤다."""
    folder = tmp_path / "2026-09-21_acme"
    folder.mkdir()
    shutil.copy(FIXTURES / "sample_input.csv", folder / "input.csv")
    shutil.copy(FIXTURES / "sample_config.json", folder / "config.json")
    batch_classify.main(
        ["--input", str(folder / "input.csv"), "--config", str(folder / "config.json"),
         "--out", str(folder / "output.csv"), "--dry-run"]
    )
    review = common.read_csv(folder / "output_review.csv")
    for row in review:
        if row["row"] == "15":
            row["label"] = "home"
    # 엑셀에서 정렬해 저장한 상황
    review.reverse()
    common.write_csv(folder / "output_review.csv", review, list(review[0]))
    return folder


def packaged(job, *extra):
    package.main(["--job", str(job), *extra])
    return job


def test_review_labels_are_merged_and_reviewed_rows_marked(job):
    final = common.read_csv(packaged(job) / "final.csv")
    assert len(final) == 60
    assert (final[14]["label"], final[14]["reviewed"]) == ("home", "1")
    assert (final[0]["label"], final[0]["reviewed"]) == ("electronics", "0")
    assert sum(row["reviewed"] == "1" for row in final) == 20


def test_delivered_columns_drop_internal_fields(job):
    final = common.read_csv(packaged(job) / "final.csv")
    assert list(final[0]) == [
        "id", "title", "brand", "description", "label", "confidence", "needs_review", "reviewed",
    ]


def test_review_row_outside_the_output_is_rejected(job):
    review = common.read_csv(job / "output_review.csv")
    review[0]["row"] = "61"
    common.write_csv(job / "output_review.csv", review, list(review[0]))
    with pytest.raises(SystemExit):
        package.main(["--job", str(job)])


def test_xlsx_has_two_sheets_and_three_ordered_highlight_rules(job):
    book = load_workbook(packaged(job) / "result.xlsx")
    assert book.sheetnames == ["Results", "Summary"]
    sheet = book["Results"]
    assert [c.value for c in sheet[1]][-4:] == ["label", "confidence", "needs_review", "reviewed"]
    assert all(c.font.bold for c in sheet[1])
    assert sheet.freeze_panes == "A2"
    assert sheet.auto_filter.ref == "A1:H61"
    assert sheet["F2"].value == 0.97

    (formatting,) = list(sheet.conditional_formatting)
    assert str(formatting.sqref) == "A2:H61"
    rules = sorted(formatting.rules, key=lambda rule: rule.priority)
    assert [(rule.formula[0], rule.dxf.fill.end_color.rgb[-6:], rule.stopIfTrue) for rule in rules] == [
        ("$H2=1", "E2F0D9", True),
        ('OR($E2="other")', "F8CECE", True),
        ('OR(AND($F2<>"",$F2<0.75))', "FFF2CC", True),
    ]


def test_summary_sheet_holds_label_and_band_tables(job):
    summary = load_workbook(packaged(job) / "result.xlsx")["Summary"]
    cells = [[c.value for c in row] for row in summary.iter_rows()]
    assert cells[0] == ["Label", "Rows", "%"]
    assert cells[1] == ["electronics", 21, 35.0]
    assert ["Confidence (threshold 0.75)", "Rows", "%"] in cells
    assert [">= 0.90", 28, 46.7] in cells


def test_report_fills_every_placeholder(job):
    report = (packaged(job, "--accuracy", "0.94", "--hours", "2.5") / "report.md").read_text(encoding="utf-8")
    assert "{" not in report and "}" not in report
    assert report.startswith("# Classification Report — acme\n")
    assert "**Rows**: 60  **Turnaround**: 2.5h" in report
    assert "- Auto-confirmed: 40 rows (66.7%)" in report
    assert "- Manually reviewed: 20 rows (33.3%) — every row under 0.75 confidence" in report
    assert "- Spot-check accuracy on reviewed sample: 94.0%" in report
    assert "| home | 15 | 25.0 |" in report
    assert "`electronics` and `home` overlap: 8 rows" in report


def test_report_without_accuracy_or_hours_says_na(job):
    report = (packaged(job) / "report.md").read_text(encoding="utf-8")
    assert "**Turnaround**: n/a" in report
    assert "Spot-check accuracy on reviewed sample: n/a" in report


def test_edited_diagnosis_file_wins_over_a_fresh_one(job):
    (job / "diagnosis.md").write_text("Hand-written diagnosis.\n", encoding="utf-8")
    report = (packaged(job) / "report.md").read_text(encoding="utf-8")
    assert "## Taxonomy diagnosis\nHand-written diagnosis.\n" in report


def test_rules_json_is_questions_only_with_tuning_notes_above_criteria(job):
    (job / "notes.md").write_text("## category\nMoved kitchen appliances to home.\n", encoding="utf-8")
    rules = json.loads((packaged(job) / "rules.json").read_text(encoding="utf-8"))
    assert list(rules) == ["questions"]
    (question,) = rules["questions"]
    assert list(question) == ["key", "type", "instructions", "_comment", "criteria"]
    assert question["_comment"] == "Moved kitchen appliances to home."
    assert list(question["criteria"]) == ["electronics", "apparel", "home", "toys", "other"]


def test_rules_json_has_no_comment_without_notes(job):
    rules = json.loads((packaged(job) / "rules.json").read_text(encoding="utf-8"))
    assert "_comment" not in rules["questions"][0]


def test_zip_holds_the_four_deliverables(job):
    with zipfile.ZipFile(packaged(job) / "deliver.zip") as archive:
        assert sorted(archive.namelist()) == ["report.md", "result.csv", "result.xlsx", "rules.json"]
        assert archive.read("result.csv") == (job / "final.csv").read_bytes()


def test_primary_label_edit_reaches_both_columns_for_several_questions():
    config = common.normalize_config(
        {
            "questions": [
                {"key": "category", "criteria": {"billing": "Money"}},
                {"key": "urgency", "type": "score", "criteria": ["low", "high"]},
            ],
            "text_col": "body",
        }
    )
    out = [{"body": "x", "label": "other", "category_label": "other", "urgency_label": "0"}]
    review = [{"row": "1", "body": "x", "label": "billing", "category_label": "other", "urgency_label": "1"}]
    (merged,) = package.merge_review(out, review, config)
    assert (merged["label"], merged["category_label"], merged["urgency_label"], merged["reviewed"]) == (
        "billing", "billing", "1", 1,
    )
