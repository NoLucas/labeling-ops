"""라벨이 있는 CSV/parquet를 하네스용 dev / holdout 조각으로 나눈다. parquet는 pyarrow가 필요하다.

python bench/prepare_split.py --input a.parquet [b.parquet ...] --text-col text --label-col label \
    --out jobs/bench/products/data --dev 1500 --holdout 3000 [--map none=other] [--lower]
"""

from __future__ import annotations

import argparse
import csv
import random
from collections import Counter
from pathlib import Path

SEED = 20260922


def read_rows(path: str) -> list[dict]:
    if path.endswith(".parquet"):
        import pyarrow.parquet as pq

        return pq.read_table(path).to_pylist()
    with open(path, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--input", nargs="+", required=True)
    parser.add_argument("--text-col", required=True)
    parser.add_argument("--label-col", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--dev", type=int, required=True)
    parser.add_argument("--holdout", type=int, required=True)
    parser.add_argument("--map", nargs="*", default=[], help="라벨 바꾸기, 예: none=other")
    parser.add_argument("--lower", action="store_true", help="라벨을 소문자로")
    args = parser.parse_args()

    renames = dict(pair.split("=") for pair in args.map)
    rows = [row for path in args.input for row in read_rows(path)]
    seen, unique = set(), []
    for row in rows:
        text = " ".join(str(row[args.text_col]).split())
        if text and text not in seen:
            seen.add(text)
            label = str(row[args.label_col])
            label = label.lower() if args.lower else label
            unique.append((text, renames.get(label, label)))
    random.Random(SEED).shuffle(unique)

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    start = 0
    for split, size in (("dev", args.dev), ("holdout", args.holdout)):
        part = [(f"R{i:05d}", text, label) for i, (text, label) in enumerate(unique[start : start + size], start + 1)]
        start += size
        for name, header, cols in ((f"{split}.csv", ["id", "text"], (0, 1)), (f"{split}_truth.csv", ["id", "truth"], (0, 2))):
            with open(out / name, "w", newline="", encoding="utf-8-sig") as f:
                writer = csv.writer(f)
                writer.writerow(header)
                writer.writerows([row[c] for c in cols] for row in part)
        print(split, len(part), dict(Counter(label for _, _, label in part).most_common(4)), "...")
    print("rows read", len(rows), "unique texts", len(unique))


if __name__ == "__main__":
    main()
