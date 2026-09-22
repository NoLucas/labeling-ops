"""캐시된 벤치마크 실행의 검수 대상 행을 Claude로 다시 판정해, 사람 없이 나가는 납품 정확도를 잰다.

python bench/ai_review_eval.py --root jobs/bench/flipkart --name tuned-2 --split holdout [--budget 0.10] [--limit N]

Jev 호출은 없다(캐시 재사용). Claude 호출은 검수 대상 행 수만큼이고, 결과는 <run>/ai_review_<budget>.json에 남는다.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import ai_review  # noqa: E402
import common  # noqa: E402
import scoring  # noqa: E402


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--root", required=True)
    parser.add_argument("--name", required=True)
    parser.add_argument("--split", default="holdout")
    parser.add_argument("--budget", type=float, default=0.10, help="검수 대상 비율")
    parser.add_argument("--limit", type=int, help="검수 대상 중 앞 N행만 (비용 확인용)")
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--examples", type=int, default=0, help="dev 정답에서 라벨별로 고르게 뽑아 예시로 넣을 행 수")
    parser.add_argument("--tag", default="", help="결과 파일 이름에 붙일 표시")
    args = parser.parse_args(argv)

    root = (ROOT / args.root).resolve()
    run_dir = root / "runs" / args.name / args.split
    config = common.load_config(run_dir / "config.json")
    rows = common.read_csv(run_dir / "output.csv")
    truth = {r["id"]: r["truth"] for r in common.read_csv(root / "data" / f"{args.split}_truth.csv")}
    members = scoring.ensemble_members(config)
    label_col = members[0][0]
    picked = sorted(scoring.review_set(rows, members, args.budget))[: args.limit]

    examples = []
    if args.examples:
        dev = common.read_csv(root / "data" / "dev.csv")
        dev_truth = {r["id"]: r["truth"] for r in common.read_csv(root / "data" / "dev_truth.csv")}
        key = config["questions"][0]["key"]
        by_label = {}
        for r in dev:
            by_label.setdefault(dev_truth[r["id"]], []).append(r)
        labels = sorted(by_label)
        i = 0
        while len(examples) < args.examples and any(by_label.values()):
            bucket = by_label[labels[i % len(labels)]]
            if bucket:
                r = bucket.pop(0); examples.append((r, {key: dev_truth[r["id"]]}))
            i += 1
    reviewer, cost = ai_review.claude_reviewer(config, examples=examples)
    reviewed = ai_review.review_rows([rows[i] for i in picked], config, reviewer, args.workers)
    before = sum(rows[i][label_col] == truth[rows[i]["id"]] for i in picked)
    after = sum(r[label_col] == truth[r["id"]] for r in reviewed)
    fixed = sum(1 for i, r in zip(picked, reviewed) if r[label_col] == truth[r["id"]] != rows[i][label_col])
    broke = sum(1 for i, r in zip(picked, reviewed) if rows[i][label_col] == truth[rows[i]["id"]] != r[label_col])

    total = len(rows)
    scale = len(scoring.review_set(rows, members, args.budget)) / max(len(picked), 1)
    wrong_outside = sum(rows[i][label_col] != truth[rows[i]["id"]] for i in range(total) if i not in set(picked))
    result = {
        "rows": total, "review_share": args.budget, "reviewed_rows": len(picked),
        "model_accuracy": round(100 * sum(r[label_col] == truth[r["id"]] for r in rows) / total, 2),
        "reviewed_rows_correct_before": before, "reviewed_rows_correct_after": after,
        "fixed": fixed, "broke": broke, "sign_test_p": round(scoring.sign_test_p(fixed, broke), 4),
        "delivered_accuracy_perfect_reviewer": round(100 * (total - wrong_outside) / total, 2) if not args.limit else None,
        "delivered_accuracy_ai_reviewer": round(100 * (total - wrong_outside - (len(picked) - after)) / total, 2) if not args.limit else None,
        "claude_cost_usd": round(cost(), 4), "claude_cost_per_1000_reviewed_usd": round(1000 * cost() / max(len(picked), 1), 2),
        "extrapolated_scale": round(scale, 2),
        "examples": len(examples),
    }
    out = run_dir / f"ai_review_{int(100 * args.budget)}{'_limit' + str(args.limit) if args.limit else ''}{args.tag}.json"
    out.write_text(json.dumps(result, indent=2), encoding="utf-8")
    common.write_csv(out.with_suffix(".csv"), [{**r, "truth": truth[r["id"]]} for r in reviewed], [*reviewed[0], "truth"])
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
