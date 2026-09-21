"""config 로드, CSV IO, 출력 컬럼 계약, 비용 추정. 모든 도구가 여기만 본다."""

from __future__ import annotations

import copy
import csv
import json
import os
import re
from collections import Counter
from pathlib import Path

# jev-latest 금지. 릴리스마다 confidence 분포가 달라져 임계값 튜닝이 흔들린다.
MODEL = "jev-1.13.0"

USD_PER_MILLION_INPUT_TOKENS = 0.042
# 영어 기준 어림값. 실제 호출에서는 API가 돌려주는 usage로 계산한다.
CHARS_PER_TOKEN = 4

OTHER = "other"
OTHER_DESCRIPTION = "Does not fit any category above"
DEFAULT_THRESHOLD = 0.75
DEFAULT_LANGUAGE = "en"
LEGACY_KEY = "label"

RESULT_FIELDS = ("label", "confidence", "needs_review", "note")
PROBS_FIELD = "probs_json"
QUESTION_TYPES = ("choice", "score")


ENV_FILE = Path(__file__).resolve().parent.parent / ".env"


class ConfigError(ValueError):
    pass


def load_env(path=ENV_FILE) -> None:
    """.env의 값을 환경 변수로 올린다. 이미 설정된 변수는 건드리지 않는다. KEY=값, KEY: 값 둘 다 읽는다."""
    if not Path(path).exists():
        return
    for line in Path(path).read_text(encoding="utf-8-sig").splitlines():
        match = re.fullmatch(r"\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*[=:]\s*(.*?)\s*", line)
        if match and not line.lstrip().startswith("#"):
            os.environ.setdefault(match.group(1), match.group(2).strip("\"'"))


def load_config(path) -> dict:
    raw = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    return normalize_config(raw)


def normalize_config(raw: dict) -> dict:
    """어떤 형식으로 들어오든 questions 배열 하나로 만든다. 입력은 건드리지 않는다."""
    if "questions" in raw:
        questions = copy.deepcopy(raw["questions"])
    elif "criteria" in raw:
        questions = [
            {
                "key": raw.get("key", LEGACY_KEY),
                "instructions": raw.get("instructions"),
                "criteria": copy.deepcopy(raw["criteria"]),
            }
        ]
    else:
        raise ConfigError('config needs "questions" (or legacy "criteria")')

    if not questions:
        raise ConfigError('"questions" is empty')
    if not raw.get("text_col"):
        raise ConfigError('config needs "text_col"')

    keys = [q.get("key") for q in questions]
    if any(not k for k in keys):
        raise ConfigError('every question needs a "key"')
    if len(set(keys)) != len(keys):
        raise ConfigError(f"duplicate question keys: {keys}")

    threshold = float(raw.get("review_threshold", DEFAULT_THRESHOLD))
    if not 0 < threshold < 1:
        raise ConfigError(f"review_threshold must be between 0 and 1, got {threshold}")

    return {
        "job_type": raw.get("job_type", ""),
        "questions": [_normalize_question(q) for q in questions],
        "text_col": raw["text_col"],
        "context_cols": list(raw.get("context_cols", [])),
        "review_threshold": threshold,
        "language": raw.get("language", DEFAULT_LANGUAGE),
    }


def _normalize_question(q: dict) -> dict:
    qtype = q.get("type", "choice")
    criteria = q.get("criteria")
    if qtype not in QUESTION_TYPES:
        raise ConfigError(f'question "{q["key"]}": unknown type "{qtype}"')
    if qtype == "choice":
        if not isinstance(criteria, dict) or not criteria:
            raise ConfigError(f'choice question "{q["key"]}" needs a criteria object')
        criteria = dict(criteria)
        criteria.setdefault(OTHER, OTHER_DESCRIPTION)
    elif not isinstance(criteria, list) or not criteria:
        raise ConfigError(f'score question "{q["key"]}" needs a nonempty criteria list')
    return {
        "key": q["key"],
        "type": qtype,
        "instructions": q.get("instructions"),
        "criteria": criteria,
    }


def answer_fields(config: dict) -> list[tuple]:
    """질문별 (question, 라벨 컬럼, 신뢰도 컬럼). 질문이 하나면 label/confidence가 곧 그 질문이다."""
    questions = config["questions"]
    if len(questions) == 1:
        return [(questions[0], "label", "confidence")]
    return [(q, f'{q["key"]}_label', f'{q["key"]}_confidence') for q in questions]


def output_fields(input_fields, config: dict) -> list[str]:
    """§3.1 컬럼 계약. 원본 → label/confidence/needs_review/note → 질문별 컬럼 → probs_json."""
    added = list(RESULT_FIELDS)
    for _, label_col, confidence_col in answer_fields(config):
        if label_col not in added:
            added += [label_col, confidence_col]
    added.append(PROBS_FIELD)
    clash = [f for f in input_fields if f in added]
    if clash:
        raise ConfigError(f"input already has result columns: {clash}")
    return list(input_fields) + added


def read_csv(path) -> list[dict]:
    with open(path, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def write_csv(path, rows, fields) -> None:
    # utf-8-sig: 엑셀이 BOM 없이는 한글·특수문자를 깨뜨린다.
    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.DictWriter(f, fieldnames=list(fields))
        writer.writeheader()
        writer.writerows(rows)


def cost_of_tokens(input_tokens: int) -> float:
    return input_tokens / 1_000_000 * USD_PER_MILLION_INPUT_TOKENS


def estimate_cost(rows, config: dict) -> float:
    """호출 전 어림 비용(USD). 행마다 state와 질문 전체가 입력 토큰으로 들어간다."""
    cols = [config["text_col"], *config["context_cols"]]
    question_chars = len(json.dumps(config["questions"], ensure_ascii=False))
    chars = sum(question_chars + sum(len(row.get(c) or "") for c in cols) for row in rows)
    return cost_of_tokens(chars // CHARS_PER_TOKEN)


def _pct(count: int, total: int) -> float:
    return round(100 * count / total, 1) if total else 0.0


def confidence_bands(rows, threshold: float, key: str = "confidence") -> list[tuple]:
    """(구간 이름, 건수, %) 목록. 임계값이 구간 경계 중 하나가 된다."""
    edges = sorted({0.5, threshold, 0.9}, reverse=True)
    names = [f">= {edges[0]:.2f}"]
    names += [f"{lo:.2f} - {hi:.2f}" for hi, lo in zip(edges, edges[1:])]
    names.append(f"< {edges[-1]:.2f}")
    counts = [0] * len(names)
    failed = 0
    for row in rows:
        value = row.get(key, "")
        if value == "":
            failed += 1
            continue
        confidence = float(value)
        band = next((i for i, edge in enumerate(edges) if confidence >= edge), len(edges))
        counts[band] += 1
    total = len(rows)
    bands = [(name, n, _pct(n, total)) for name, n in zip(names, counts)]
    if failed:
        bands.append(("no score", failed, _pct(failed, total)))
    return bands


def label_distribution(rows, key: str = "label") -> list[tuple]:
    """(라벨, 건수, %) 목록, 건수 내림차순. 빈 라벨은 실패 행이다."""
    counts = Counter(row.get(key) or "(unlabeled)" for row in rows)
    total = len(rows)
    ordered = sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    return [(label, n, _pct(n, total)) for label, n in ordered]
