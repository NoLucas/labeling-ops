"""튜닝 시도 하나를 돌리고 채점한다. 한 이름은 한 config에만 쓸 수 있고, 같은 시도는 다시 과금되지 않는다.

python bench/experiment.py --name boundary-1 --config jobs/tuning/variants/boundary/1.json \
    [--split dev] [--baseline baseline] [--limit N] [--clean-html]

결과는 jobs/tuning/runs/<name>/<split>/ 에 output.csv, config.json, run.json, score.json, errors.csv.
"""

from __future__ import annotations

import argparse
import hashlib
import html
import json
import os
import re
import shutil
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import batch_classify  # noqa: E402
import common  # noqa: E402
import scoring  # noqa: E402

DEFAULT_ROOT = "jobs/tuning"
SPLITS = ("dev", "holdout", "fresh")
# 튜닝 전체가 쓸 수 있는 API 비용 상한(USD). 모든 시도의 run.json을 합산해 넘으면 실행을 거부한다.
COST_CAP_USD = 2.50
# dev 시도는 여기서 멈춘다. 남는 금액은 최종 판정(holdout, fresh)의 몫이다.
DEV_COST_CAP_USD = 1.90
# holdout과 fresh는 최종 판정 때만 연다. 튜닝 중에 한 번이라도 보면 더는 held-out이 아니다.
FINAL_SPLITS_ENV = "LOPS_FINAL"
WORKERS = 8
TAG = re.compile(r"<[^>]{1,80}>")


def clean_html(text: str) -> str:
    return " ".join(TAG.sub(" ", html.unescape(html.unescape(text))).split())


def spent_so_far(root: Path) -> float:
    return sum(json.loads(p.read_text(encoding="utf-8"))["cost_usd"] for p in (root / "runs").glob("*/*/run.json"))


def run(root: Path, name: str, config_path: Path, split: str, limit, use_clean_html: bool) -> Path:
    config = common.load_config(config_path)
    if "{{" in json.dumps(config["questions"]):
        raise SystemExit(f"{config_path} still has a {{{{...}}}} placeholder")
    identity = json.dumps([config, split, limit, use_clean_html], sort_keys=True, ensure_ascii=False)
    key = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:12]
    run_dir = root / "runs" / name / split
    run_file = run_dir / "run.json"
    if run_file.exists():
        if json.loads(run_file.read_text(encoding="utf-8"))["key"] != key:
            raise SystemExit(f'"{name}" was already run on {split} with a different config or options. Pick a new name.')
        print(f"reusing {run_dir} (no API calls)", file=sys.stderr)
        return run_dir

    if split != "dev" and os.environ.get(FINAL_SPLITS_ENV) != "1":
        raise SystemExit(f"{split} is locked until the final verdict. Tune on dev.")
    spent = spent_so_far(root)
    cap = DEV_COST_CAP_USD if split == "dev" else COST_CAP_USD
    if spent >= cap:
        raise SystemExit(f"cost cap reached: ${spent:.3f} of ${cap:.2f} spent. No more live runs on {split}.")

    rows = common.read_csv(root / "data" / f"{split}.csv")[:limit]
    text_col = config["text_col"]
    if use_clean_html:
        rows = [{**row, text_col: clean_html(row[text_col])} for row in rows]
    fields = common.output_fields(list(rows[0]), config)
    source = batch_classify.jev_source(config)
    started = time.monotonic()
    out_rows, tokens = batch_classify.classify_rows(rows, config, source, WORKERS)
    failed = [i for i, row in enumerate(out_rows) if row["note"].startswith("error:")]
    if failed:
        retried, more_tokens = batch_classify.classify_rows([rows[i] for i in failed], config, source, WORKERS)
        tokens += more_tokens
        for i, row in zip(failed, retried):
            out_rows[i] = row

    run_dir.mkdir(parents=True, exist_ok=True)
    common.write_csv(run_dir / "output.csv", out_rows, fields)
    shutil.copy(config_path, run_dir / "config.json")
    run_file.write_text(
        json.dumps(
            {
                "key": key,
                "split": split,
                "rows": len(out_rows),
                "clean_html": use_clean_html,
                "input_tokens": tokens,
                "cost_usd": round(common.cost_of_tokens(tokens), 5),
                "seconds": round(time.monotonic() - started, 1),
                "error_rows": sum(1 for row in out_rows if row["note"].startswith("error:")),
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    return run_dir


def score_run(root: Path, run_dir: Path, split: str, baseline: str | None) -> dict:
    config = common.load_config(run_dir / "config.json")
    rows = common.read_csv(run_dir / "output.csv")
    truth = {row["id"]: row["truth"] for row in common.read_csv(root / "data" / f"{split}_truth.csv")}
    baseline_rows = None
    baseline_dir = root / "runs" / baseline / split if baseline else None
    if baseline_dir and baseline_dir != run_dir and (baseline_dir / "output.csv").exists():
        ids = {row["id"] for row in rows}
        baseline_rows = [row for row in common.read_csv(baseline_dir / "output.csv") if row["id"] in ids]
        if len(baseline_rows) != len(rows):
            baseline_rows = None
    result = scoring.score(rows, truth, config, baseline_rows=baseline_rows)
    result["run"] = json.loads((run_dir / "run.json").read_text(encoding="utf-8"))
    (run_dir / "score.json").write_text(json.dumps(result, indent=2), encoding="utf-8")

    members = scoring.ensemble_members(config)
    reviewed = scoring.review_set(rows, members)
    label_cols = [label_col for label_col, _ in members]
    errors = [
        {
            "id": row["id"],
            "truth": truth[row["id"]],
            **{col: row[col] for col in label_cols},
            "confidence": row["confidence"],
            "in_review_set": int(i in reviewed),
            "text": row[config["text_col"]],
        }
        for i, row in enumerate(rows)
        if row[label_cols[0]] != truth[row["id"]]
    ]
    if errors:
        common.write_csv(run_dir / "errors.csv", errors, list(errors[0]))
    return result


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--name", required=True)
    parser.add_argument("--config", required=True)
    parser.add_argument("--root", default=DEFAULT_ROOT)
    parser.add_argument("--split", choices=SPLITS, default="dev")
    parser.add_argument("--baseline", default="baseline")
    parser.add_argument("--limit", type=int)
    parser.add_argument("--clean-html", action="store_true", help="분류 전에 HTML 엔티티와 태그를 지운다")
    args = parser.parse_args(argv)

    root = (ROOT / args.root).resolve()
    run_dir = run(root, args.name, Path(args.config), args.split, args.limit, args.clean_html)
    result = score_run(root, run_dir, args.split, args.baseline)
    print(json.dumps(result, indent=2))
    print(f"spent so far: ${spent_so_far(root):.3f} of ${COST_CAP_USD:.2f}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
