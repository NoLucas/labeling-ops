"""output.csv의 확률 분포로 고객 카테고리 체계의 구조적 문제를 찾는다.

python tools/diagnose.py --input jobs/X/output.csv --config jobs/X/config.json --out jobs/X/diagnosis.md
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

import common

CLOSE_MARGIN = 0.20
MAX_OVERLAP_PAIRS = 3
# 1만 건이면 어느 쌍이든 몇 행은 걸린다. 그래서 바닥을 두되 낮게 둔다.
# AG News 5,000건 실측에서 가장 큰 혼동 쌍이 전체의 0.9%였다. 1%로 두면 그것을 놓친다.
MIN_OVERLAP_SHARE = 0.005
MIN_OVERLAP_ROWS = 2
EMPTY_SHARE = 0.01
OTHER_SHARE = 0.05
OTHER_SAMPLES = 10
SAMPLE_CHARS = 160
NO_ISSUES = "No structural issues found in your taxonomy."


@dataclass(frozen=True)
class Finding:
    kind: str  # "overlap" | "empty" | "other"
    labels: tuple
    count: int
    message: str
    samples: list = field(default_factory=list)


def _pct(count: int, total: int) -> str:
    return f"{100 * count / total:.1f}"


def diagnose_question(rows, question: dict, label_col: str, text_col: str) -> list[Finding]:
    key = question["key"]
    order = list(question["criteria"])
    total = len(rows)
    findings = []

    close_pairs = Counter()
    for row in rows:
        probs = json.loads(row.get(common.PROBS_FIELD) or "{}").get(key)
        if not probs or len(probs) < 2:
            continue
        first, second = sorted(probs, key=probs.get, reverse=True)[:2]
        # 0.6 - 0.4 는 0.19999...가 된다. 반올림하지 않으면 경계값이 겹침으로 잡힌다.
        if round(probs[first] - probs[second], 6) < CLOSE_MARGIN:
            close_pairs[tuple(sorted((first, second), key=order.index))] += 1
    for (a, b), n in close_pairs.most_common(MAX_OVERLAP_PAIRS):
        if n >= max(MIN_OVERLAP_ROWS, MIN_OVERLAP_SHARE * total):
            message = f"`{a}` and `{b}` overlap: {n} rows sat between them. Consider clarifying the boundary."
            findings.append(Finding("overlap", (a, b), n, message))

    assigned = Counter(row[label_col] for row in rows if row[label_col])
    for label in order:
        n = assigned[label]
        if label != common.OTHER and n < EMPTY_SHARE * total:
            message = (
                f"`{label}` received {n} rows ({_pct(n, total)}%). "
                "Either rare in your data or defined too narrowly."
            )
            findings.append(Finding("empty", (label,), n, message))

    others = [row for row in rows if row[label_col] == common.OTHER]
    if len(others) >= OTHER_SHARE * total:
        # other 확률이 높은 행일수록 "어디에도 안 맞는다"가 분명해서 빠진 카테고리를 찾기 좋다.
        def other_probability(row):
            return json.loads(row[common.PROBS_FIELD])[key][common.OTHER]

        ranked = sorted(others, key=other_probability, reverse=True)
        samples = [" ".join(row[text_col].split())[:SAMPLE_CHARS] for row in ranked[:OTHER_SAMPLES]]
        message = (
            f"{_pct(len(others), total)}% of rows fit no category. "
            f"Sample of {len(samples)} attached — a category may be missing."
        )
        findings.append(Finding("other", (common.OTHER,), len(others), message, samples))
    return findings


def diagnose(rows, config: dict) -> dict[str, list[Finding]]:
    """choice 질문별 발견 사항. score 질문은 카테고리 체계가 아니라서 보지 않는다."""
    return {
        question["key"]: diagnose_question(rows, question, label_col, config["text_col"])
        for question, label_col, _ in common.answer_fields(config)
        if question["type"] == "choice"
    }


def render(findings_by_key: dict[str, list[Finding]]) -> str:
    """report.md의 '## Taxonomy diagnosis' 아래에 그대로 들어간다. 그래서 H1/H2를 쓰지 않는다."""
    if not any(findings_by_key.values()):
        return NO_ISSUES + "\n"
    lines = []
    for key, findings in findings_by_key.items():
        if not findings:
            continue
        if len(findings_by_key) > 1:
            lines += [f"### {key}", ""]
        for finding in findings:
            lines.append(f"- {finding.message}")
            lines += [f"  - {sample}" for sample in finding.samples]
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--input", required=True)
    parser.add_argument("--config", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args(argv)

    rows = common.read_csv(args.input)
    if not rows:
        raise SystemExit(f"{args.input} has no rows")
    findings_by_key = diagnose(rows, common.load_config(args.config))
    Path(args.out).write_text(render(findings_by_key), encoding="utf-8")
    count = sum(len(f) for f in findings_by_key.values())
    print(f"{count} findings -> {args.out}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
