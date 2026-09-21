"""임계값을 바꾸면 검수량과 빠져나가는 오답이 어떻게 바뀌는지 표로 보여준다. API를 부르지 않는다.

python bench/threshold_sweep.py --labels jobs/X/output.csv --truth jobs/X/truth.csv [--id-col id]

truth.csv는 id, truth 두 컬럼. 일부 행만 있어도 된다(손으로 라벨링한 표본). 그 행들만 채점한다.
검수 대상은 batch_classify와 같은 규칙이다: 신뢰도가 임계값 미만이거나, other이거나, 라벨이 없는 행.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import common  # noqa: E402

THRESHOLDS = [0.50, 0.60, 0.70, 0.75, 0.80, 0.85, 0.90, 0.95, 0.98]


def sweep(rows, truth: dict, id_col: str = "id", thresholds=THRESHOLDS) -> list[dict]:
    scored = [row for row in rows if row[id_col] in truth]
    total = len(scored)
    table = []
    for threshold in thresholds:
        auto = [
            row for row in scored
            if row["label"] not in ("", common.OTHER) and float(row["confidence"]) >= threshold
        ]
        escaped = sum(row["label"] != truth[row[id_col]] for row in auto)
        table.append(
            {
                "threshold": threshold,
                "review_pct": round(100 * (total - len(auto)) / total, 1),
                "auto_accuracy": round(100 * (len(auto) - escaped) / len(auto), 1) if auto else None,
                "escaped_pct": round(100 * escaped / total, 2),
            }
        )
    return table


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--labels", required=True)
    parser.add_argument("--truth", required=True)
    parser.add_argument("--id-col", default="id")
    args = parser.parse_args(argv)

    truth = {row[args.id_col]: row["truth"] for row in common.read_csv(args.truth)}
    table = sweep(common.read_csv(args.labels), truth, args.id_col)
    print("threshold  review%  auto-confirmed accuracy  wrong rows that skip review (% of all)")
    for line in table:
        print(f'{line["threshold"]:>9.2f}  {line["review_pct"]:>7.1f}  {line["auto_accuracy"]:>23}  {line["escaped_pct"]:>10.2f}')
    return 0


if __name__ == "__main__":
    sys.exit(main())
