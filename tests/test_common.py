import json
import os

import pytest

import common


def choice_config(**overrides):
    config = {
        "questions": [{"key": "category", "criteria": {"a": "A things", "other": "None of these"}}],
        "text_col": "text",
    }
    return {**config, **overrides}


def test_legacy_single_question_config_becomes_questions():
    config = common.normalize_config(
        {"instructions": "Pick one", "criteria": {"a": "A things", "b": "B things"}, "text_col": "text"}
    )
    assert config["questions"] == [
        {
            "key": "label",
            "type": "choice",
            "instructions": "Pick one",
            "criteria": {"a": "A things", "b": "B things", "other": "Does not fit any category above"},
        }
    ]


def test_other_is_added_when_missing():
    raw = choice_config(questions=[{"key": "category", "criteria": {"a": "A things"}}])
    config = common.normalize_config(raw)
    assert list(config["questions"][0]["criteria"]) == ["a", "other"]
    assert raw["questions"][0]["criteria"] == {"a": "A things"}


def test_existing_other_description_is_kept():
    config = common.normalize_config(choice_config())
    assert config["questions"][0]["criteria"]["other"] == "None of these"


def test_score_question_keeps_its_list_criteria():
    raw = choice_config(questions=[{"key": "urgency", "type": "score", "criteria": ["Can wait", "Today"]}])
    assert common.normalize_config(raw)["questions"][0]["criteria"] == ["Can wait", "Today"]


def test_defaults():
    config = common.normalize_config(choice_config())
    assert config["review_threshold"] == 0.75
    assert config["context_cols"] == []
    assert config["language"] == "en"


@pytest.mark.parametrize(
    "raw",
    [
        {"text_col": "text"},
        {"questions": [], "text_col": "text"},
        {"questions": [{"key": "c", "criteria": {"a": "A"}}]},
        choice_config(review_threshold=1.5),
        choice_config(questions=[{"key": "c", "type": "rank", "criteria": {"a": "A"}}]),
        choice_config(questions=[{"key": "c", "type": "score", "criteria": []}]),
        choice_config(questions=[{"key": "c", "criteria": {"a": "A"}}, {"key": "c", "criteria": {"b": "B"}}]),
    ],
)
def test_invalid_config_is_rejected(raw):
    with pytest.raises(common.ConfigError):
        common.normalize_config(raw)


def test_load_config_reads_a_file_with_bom(tmp_path):
    path = tmp_path / "config.json"
    path.write_text(json.dumps(choice_config()), encoding="utf-8-sig")
    assert common.load_config(path)["text_col"] == "text"


def test_output_fields_for_one_question():
    config = common.normalize_config(choice_config())
    assert common.output_fields(["id", "text"], config) == [
        "id", "text", "label", "confidence", "needs_review", "note", "probs_json",
    ]


def test_output_fields_for_several_questions():
    questions = [
        {"key": "category", "criteria": {"a": "A"}},
        {"key": "urgency", "type": "score", "criteria": ["low", "high"]},
    ]
    config = common.normalize_config(choice_config(questions=questions))
    assert common.output_fields(["text"], config) == [
        "text", "label", "confidence", "needs_review", "note",
        "category_label", "category_confidence", "urgency_label", "urgency_confidence", "probs_json",
    ]


def test_input_that_already_has_a_result_column_is_rejected():
    config = common.normalize_config(choice_config())
    with pytest.raises(common.ConfigError):
        common.output_fields(["text", "label"], config)


def test_confidence_bands_use_the_threshold_as_an_edge():
    rows = [{"confidence": c} for c in ["0.950", "0.900", "0.800", "0.750", "0.600", "0.500", "0.300", ""]]
    assert common.confidence_bands(rows, 0.75) == [
        (">= 0.90", 2, 25.0),
        ("0.75 - 0.90", 2, 25.0),
        ("0.50 - 0.75", 2, 25.0),
        ("< 0.50", 1, 12.5),
        ("no score", 1, 12.5),
    ]


def test_label_distribution_sorts_by_count_and_names_failures():
    rows = [{"label": "a"}, {"label": "b"}, {"label": "b"}, {"label": ""}]
    assert common.label_distribution(rows) == [("b", 2, 50.0), ("(unlabeled)", 1, 25.0), ("a", 1, 25.0)]


def test_csv_round_trip_writes_a_bom_for_excel(tmp_path):
    path = tmp_path / "out.csv"
    rows = [{"id": "1", "text": "한글, with comma"}]
    common.write_csv(path, rows, ["id", "text"])
    assert path.read_bytes().startswith(b"\xef\xbb\xbf")
    assert common.read_csv(path) == rows


def test_estimate_cost_counts_state_and_questions_per_row():
    config = common.normalize_config(choice_config(context_cols=["title"]))
    question_chars = len(json.dumps(config["questions"]))
    rows = [{"text": "x" * 4000, "title": "y" * 400, "ignored": "z" * 9999}] * 1000
    expected_tokens = 1000 * (question_chars + 4400) // 4
    assert common.estimate_cost(rows, config) == pytest.approx(expected_tokens * 0.042 / 1_000_000)


def test_load_env_reads_both_separators_and_keeps_existing_values(tmp_path, monkeypatch):
    lines = ["# comment", "LOPS_A=one", "LOPS_B: 'two'", "export LOPS_C = three", "LOPS_D=from-file"]
    env = tmp_path / ".env"
    env.write_text(chr(10).join(lines), encoding="utf-8")
    for name in ("LOPS_A", "LOPS_B", "LOPS_C"):
        monkeypatch.setenv(name, "")
        monkeypatch.delenv(name)
    monkeypatch.setenv("LOPS_D", "from-shell")
    common.load_env(env)
    assert [os.environ[n] for n in ("LOPS_A", "LOPS_B", "LOPS_C", "LOPS_D")] == ["one", "two", "three", "from-shell"]
