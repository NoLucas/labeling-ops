import json
from pathlib import Path

import common
import diagnose

FIXTURES = Path(__file__).resolve().parent / "fixtures"


def fixture_findings():
    rows = common.read_csv(FIXTURES / "sample_output.csv")
    config = common.load_config(FIXTURES / "sample_config.json")
    return diagnose.diagnose(rows, config)["category"]


def test_fixture_has_exactly_one_overlap_pair():
    overlaps = [f for f in fixture_findings() if f.kind == "overlap"]
    assert [(f.labels, f.count) for f in overlaps] == [(("electronics", "home"), 8)]
    assert overlaps[0].message == (
        "`electronics` and `home` overlap: 8 rows sat between them. Consider clarifying the boundary."
    )


def test_fixture_has_exactly_one_empty_category():
    empties = [f for f in fixture_findings() if f.kind == "empty"]
    assert [f.message for f in empties] == [
        "`toys` received 0 rows (0.0%). Either rare in your data or defined too narrowly."
    ]


def test_fixture_other_share_is_reported_with_the_most_certain_samples_first():
    (other,) = [f for f in fixture_findings() if f.kind == "other"]
    assert other.message == "8.3% of rows fit no category. Sample of 5 attached — a category may be missing."
    assert other.samples[0] == "Full synthetic motor oil for passenger cars, 5 quart"
    assert len(other.samples) == 5


def make_rows(specs):
    """specs: (label, {label: prob}) 목록."""
    return [
        {"text": f"row {i}", "label": label, "probs_json": json.dumps({"topic": probs})}
        for i, (label, probs) in enumerate(specs)
    ]


def topic_config(labels):
    return common.normalize_config(
        {"questions": [{"key": "topic", "criteria": dict.fromkeys(labels, "x")}], "text_col": "text"}
    )


def test_clean_taxonomy_reports_no_issues():
    specs = [("a", {"a": 0.9, "b": 0.05, "other": 0.05})] * 50 + [("b", {"a": 0.05, "b": 0.9, "other": 0.05})] * 50
    findings = diagnose.diagnose(make_rows(specs), topic_config(["a", "b"]))
    assert findings == {"topic": []}
    assert diagnose.render(findings) == "No structural issues found in your taxonomy.\n"


def test_both_directions_of_a_pair_are_counted_together():
    specs = (
        [("a", {"a": 0.5, "b": 0.45, "other": 0.05})] * 3
        + [("b", {"a": 0.45, "b": 0.5, "other": 0.05})] * 2
        + [("a", {"a": 0.9, "b": 0.05, "other": 0.05})] * 45
        + [("b", {"a": 0.05, "b": 0.9, "other": 0.05})] * 50
    )
    (finding,) = diagnose.diagnose(make_rows(specs), topic_config(["a", "b"]))["topic"]
    assert (finding.kind, finding.labels, finding.count) == ("overlap", ("a", "b"), 5)


def test_a_margin_of_exactly_point_two_is_not_close():
    specs = [("a", {"a": 0.6, "b": 0.4, "other": 0.0})] * 50 + [("b", {"a": 0.1, "b": 0.9, "other": 0.0})] * 50
    assert diagnose.diagnose(make_rows(specs), topic_config(["a", "b"]))["topic"] == []


def test_a_single_close_row_is_noise():
    specs = (
        [("a", {"a": 0.5, "b": 0.45, "other": 0.05})]
        + [("a", {"a": 0.9, "b": 0.05, "other": 0.05})] * 100
        + [("b", {"a": 0.05, "b": 0.9, "other": 0.05})] * 100
    )
    assert diagnose.diagnose(make_rows(specs), topic_config(["a", "b"]))["topic"] == []


def test_a_pair_under_half_a_percent_of_rows_is_noise():
    specs = (
        [("a", {"a": 0.5, "b": 0.45, "other": 0.05})] * 4
        + [("a", {"a": 0.9, "b": 0.05, "other": 0.05})] * 498
        + [("b", {"a": 0.05, "b": 0.9, "other": 0.05})] * 499
    )
    assert diagnose.diagnose(make_rows(specs), topic_config(["a", "b"]))["topic"] == []


def test_a_pair_just_under_one_percent_of_rows_is_reported():
    specs = (
        [("a", {"a": 0.5, "b": 0.45, "other": 0.05})] * 9
        + [("a", {"a": 0.9, "b": 0.05, "other": 0.05})] * 495
        + [("b", {"a": 0.05, "b": 0.9, "other": 0.05})] * 496
    )
    (finding,) = diagnose.diagnose(make_rows(specs), topic_config(["a", "b"]))["topic"]
    assert (finding.labels, finding.count) == (("a", "b"), 9)


def test_only_the_three_largest_pairs_are_reported():
    labels = ["a", "b", "c", "d", "e"]

    def close(first, second, n):
        probs = dict.fromkeys([*labels, "other"], 0.0) | {first: 0.5, second: 0.5}
        return [(first, probs)] * n

    specs = close("a", "b", 10) + close("a", "c", 8) + close("a", "d", 6) + close("a", "e", 4)
    specs += [(label, dict.fromkeys([*labels, "other"], 0.0) | {label: 1.0}) for label in labels] * 5
    overlaps = [f for f in diagnose.diagnose(make_rows(specs), topic_config(labels))["topic"] if f.kind == "overlap"]
    assert [f.labels for f in overlaps] == [("a", "b"), ("a", "c"), ("a", "d")]


def test_rendered_markdown_lists_samples_under_the_other_finding():
    text = diagnose.render({"category": fixture_findings()})
    lines = text.splitlines()
    assert lines[0].startswith("- `electronics` and `home` overlap")
    assert lines[2].startswith("- 8.3% of rows fit no category.")
    assert lines[3] == "  - Full synthetic motor oil for passenger cars, 5 quart"
    assert not any(line.startswith("#") for line in lines)
