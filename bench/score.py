"""정답 라벨이 있는 공개 데이터로 실측 정확도를 잰다. 납품 파이프라인에는 쓰지 않는다.

python bench/score.py --labels jobs/X/output.csv --truth jobs/X/truth.csv [--id-col id]

truth.csv는 id, truth 두 컬럼. --labels에는 output.csv(모델만)나 final.csv(검수 반영)를 넣는다.
"""

from __future__ import annotations

import argparse
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import common  # noqa: E402


def accuracy(pairs) -> str:
    pairs = list(pairs)
    if not pairs:
        return "n/a (0 rows)"
    right = sum(label == truth for label, truth in pairs)
    return f"{right}/{len(pairs)} = {100 * right / len(pairs):.1f}%"


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--labels", required=True)
    parser.add_argument("--truth", required=True)
    parser.add_argument("--id-col", default="id")
    args = parser.parse_args(argv)

    truth = {row[args.id_col]: row["truth"] for row in common.read_csv(args.truth)}
    rows = common.read_csv(args.labels)
    scored = [(row, truth[row[args.id_col]]) for row in rows]

    print(f"all rows:        {accuracy((r['label'], t) for r, t in scored)}")
    print(f"auto-confirmed:  {accuracy((r['label'], t) for r, t in scored if r['needs_review'] == '0')}")
    print(f"flagged:         {accuracy((r['label'], t) for r, t in scored if r['needs_review'] == '1')}")
    misses = Counter((t, r["label"] or "(unlabeled)") for r, t in scored if r["label"] != t)
    print("top confusions (truth -> label):")
    for (t, label), n in misses.most_common(6):
        print(f"  {t} -> {label}: {n}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
