"""정답이 있는 데이터에서 분류 결과를 채점하는 순수 함수들.

대표 지표는 escaped: 검수 예산(전체의 10%)을 가장 의심스러운 행부터 쓰고도 걸러지지 않은 오답의 비율.
검수자가 완벽하다면 고객이 받는 최종 오류율이 이 값이다. 임계값에 의존하지 않아서 변형끼리 비교할 수 있다.
"""

from __future__ import annotations

import math
from collections import Counter

import common

REVIEW_BUDGET = 0.10
# 검수 비율별 납품 정확도를 볼 지점들. 검수자가 완벽하다고 가정한 상한이다.
DELIVERY_BUDGETS = (0.05, 0.10, 0.15, 0.20)


def ensemble_members(config: dict) -> list[tuple]:
    """첫 질문과 라벨 집합이 같은 choice 질문들의 (라벨 컬럼, 신뢰도 컬럼). 같은 질문을 다르게 물은 것으로 본다."""
    fields = common.answer_fields(config)
    primary_labels = set(fields[0][0]["criteria"])
    return [
        (label_col, confidence_col)
        for question, label_col, confidence_col in fields
        if question["type"] == "choice" and set(question["criteria"]) == primary_labels
    ]


def review_priority(row: dict, members) -> float:
    """작을수록 먼저 검수한다. 실패·other는 -2, 질문끼리 답이 다르면 -1, 나머지는 가장 낮은 신뢰도."""
    labels = [row[label_col] for label_col, _ in members]
    if labels[0] in ("", common.OTHER):
        return -2.0
    if len(set(labels)) > 1:
        return -1.0
    return min(float(row[confidence_col]) for _, confidence_col in members)


def review_set(rows, members, budget: float = REVIEW_BUDGET) -> set[int]:
    size = math.ceil(budget * len(rows))
    ranked = sorted(range(len(rows)), key=lambda i: (review_priority(rows[i], members), i))
    return set(ranked[:size])


def sign_test_p(fixed: int, broke: int) -> float:
    """기준 대비 고친 행과 망가뜨린 행 수로 하는 양측 부호 검정."""
    n = fixed + broke
    if n == 0:
        return 1.0
    tail = sum(math.comb(n, k) for k in range(min(fixed, broke) + 1)) / 2**n
    return min(1.0, 2 * tail)


def score(rows, truth: dict, config: dict, id_col: str = "id", baseline_rows=None) -> dict:
    members = ensemble_members(config)
    label_col = members[0][0]
    total = len(rows)
    wrong = [row[label_col] != truth[row[id_col]] for row in rows]
    reviewed = review_set(rows, members)
    escaped = sum(1 for i, is_wrong in enumerate(wrong) if is_wrong and i not in reviewed)
    auto = [i for i, row in enumerate(rows) if str(row["needs_review"]) == "0"]
    result = {
        "rows": total,
        "accuracy": round(100 * (total - sum(wrong)) / total, 2),
        "escaped_at_10": round(100 * escaped / total, 2),
        "escaped_rows": escaped,
        "delivered_accuracy_by_review_share": {
            f"{int(100 * budget)}%": round(
                100 - 100 * sum(1 for i, w in enumerate(wrong) if w and i not in review_set(rows, members, budget)) / total, 2
            )
            for budget in DELIVERY_BUDGETS
        },
        "disagreements": sum(1 for row in rows if review_priority(row, members) == -1.0),
        "threshold": config["review_threshold"],
        "review_share_at_threshold": round(100 * (total - len(auto)) / total, 2),
        "auto_accuracy_at_threshold": round(100 * sum(not wrong[i] for i in auto) / len(auto), 2) if auto else None,
        "confusions": [
            {"truth": t, "label": label, "rows": n}
            for (t, label), n in Counter(
                (truth[row[id_col]], row[label_col] or "(unlabeled)") for row, w in zip(rows, wrong) if w
            ).most_common(8)
        ],
    }
    if baseline_rows is not None:
        base_label = {row[id_col]: row["label"] for row in baseline_rows}
        fixed = sum(1 for row, w in zip(rows, wrong) if not w and base_label[row[id_col]] != truth[row[id_col]])
        broke = sum(1 for row, w in zip(rows, wrong) if w and base_label[row[id_col]] == truth[row[id_col]])
        result["vs_baseline"] = {"fixed": fixed, "broke": broke, "sign_test_p": round(sign_test_p(fixed, broke), 4)}
    return result
