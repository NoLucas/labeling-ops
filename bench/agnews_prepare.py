"""AG News 테스트셋 7,600건을 튜닝용 세 조각으로 나눈다. pyarrow가 필요하다(파이프라인 의존성 아님).

python bench/agnews_prepare.py --parquet jobs/2026-09-21_agnews/ag_test.parquet --out jobs/tuning/data

- dev      N00001–N02000  튜닝에 쓴다. 에이전트가 오답을 읽어도 된다.
- holdout  N02001–N05000  최종 판정 전에는 어떤 변형도 돌리지 않는다.
- fresh    N05001–N07600  Phase 4에서도 분류한 적 없는 행.
시드와 정규화는 Phase 4의 input.csv와 같아서 앞 5,000건의 id가 그대로 이어진다.
"""

from __future__ import annotations

import argparse
import csv
import random
from pathlib import Path

import pyarrow.parquet as pq

SEED = 20260921
NAMES = {0: "world", 1: "sports", 2: "business", 3: "sci_tech"}
SPLITS = {"dev": (0, 2000), "holdout": (2000, 5000), "fresh": (5000, 7600)}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--parquet", required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()

    table = pq.read_table(args.parquet).to_pylist()
    random.Random(SEED).shuffle(table)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    for split, (start, stop) in SPLITS.items():
        numbered = [(f"N{i:05d}", row) for i, row in enumerate(table[start:stop], start=start + 1)]
        with open(out / f"{split}.csv", "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.writer(f)
            writer.writerow(["id", "text"])
            writer.writerows([rid, " ".join(row["text"].replace("\\", " ").split())] for rid, row in numbered)
        with open(out / f"{split}_truth.csv", "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.writer(f)
            writer.writerow(["id", "truth"])
            writer.writerows([rid, NAMES[row["label"]]] for rid, row in numbered)
        print(split, len(numbered))


if __name__ == "__main__":
    main()
