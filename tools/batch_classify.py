"""CSV 각 행을 Jev로 분류해 output.csv와 output_review.csv를 만든다.

python tools/batch_classify.py --input jobs/X/input.csv --config jobs/X/config.json \
    --out jobs/X/output.csv [--limit N] [--dry-run]
"""

from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import common

DEFAULT_FIXTURE = Path(__file__).resolve().parent.parent / "tests" / "fixtures" / "sample_output.csv"
REVIEW_ROW_FIELD = "row"
PROGRESS_EVERY = 100


@dataclass(frozen=True)
class Answer:
    label: str
    confidence: float
    probs: dict[str, float]


class RowError(Exception):
    """한 행만 실패시키는 오류. 인증 오류처럼 전체를 멈춰야 하는 것은 여기 넣지 않는다."""


def build_state(row: dict, config: dict) -> dict:
    cols = [config["text_col"], *config["context_cols"]]
    return {col: row.get(col) or "" for col in cols}


def jev_source(config: dict):
    """실제 API. 질문이 몇 개든 행당 system_one 호출은 한 번이다."""
    from typesafe_sdk import ChoiceAnswer, TypeSafeAuthenticationError, TypeSafeClient, TypeSafeError

    common.load_env()
    client = TypeSafeClient(model=common.MODEL)
    questions = {
        q["key"]: {"type": q["type"], "instructions": q["instructions"], "criteria": q["criteria"]}
        for q in config["questions"]
    }

    def answer(index: int, row: dict):
        try:
            response = client.system_one(state=build_state(row, config), questions=questions)
        except TypeSafeAuthenticationError:
            raise
        except TypeSafeError as error:
            raise RowError(str(error)) from error
        answers = {}
        for key, raw in response.answers.items():
            if isinstance(raw, ChoiceAnswer):
                answers[key] = Answer(raw.choice, raw.confidence, dict(raw.probabilities))
            else:
                probs = {str(level): p for level, p in raw.probabilities.items()}
                answers[key] = Answer(str(round(raw.score)), raw.confidence, probs)
        return answers, response.usage.input_tokens or 0

    return answer


def fixture_source(fixture_path, config: dict):
    """--dry-run. 픽스처의 probs_json을 행 순서대로 돌려준다. 신뢰도는 1위 확률로 둔다."""
    labeled = [json.loads(r[common.PROBS_FIELD]) for r in common.read_csv(fixture_path) if r["label"]]
    keys = [q["key"] for q in config["questions"]]

    def answer(index: int, row: dict):
        probs_by_key = labeled[index % len(labeled)]
        missing = [k for k in keys if k not in probs_by_key]
        if missing:
            raise SystemExit(f"dry-run fixture {fixture_path} has no answers for questions {missing}")
        answers = {}
        for key in keys:
            probs = probs_by_key[key]
            label = max(probs, key=probs.get)
            answers[key] = Answer(label, probs[label], probs)
        return answers, 0

    return answer


def failed_columns(note: str, config: dict) -> dict:
    blank = dict.fromkeys(common.output_fields([], config), "")
    return {**blank, "needs_review": 1, "note": note, common.PROBS_FIELD: "{}"}


def result_columns(answers: dict[str, Answer], config: dict) -> dict:
    """§3.1. label/confidence는 첫 질문의 것이고, needs_review는 어느 질문이든 걸리면 1이다."""
    questions = config["questions"]
    threshold = config["review_threshold"]
    primary = answers[questions[0]["key"]]
    needs_review = any(
        answers[q["key"]].confidence < threshold
        or (q["type"] == "choice" and answers[q["key"]].label == common.OTHER)
        for q in questions
    )
    columns = {
        "label": primary.label,
        "confidence": f"{primary.confidence:.3f}",
        "needs_review": int(needs_review),
        "note": "",
    }
    if len(questions) > 1:
        for q in questions:
            a = answers[q["key"]]
            columns[f'{q["key"]}_label'] = a.label
            columns[f'{q["key"]}_confidence'] = f"{a.confidence:.3f}"
    columns[common.PROBS_FIELD] = json.dumps(
        {q["key"]: answers[q["key"]].probs for q in questions}, ensure_ascii=False
    )
    return columns


def classify_rows(rows, config: dict, source, workers: int):
    done = 0

    def classify(item):
        nonlocal done
        index, row = item
        tokens = 0
        if not (row.get(config["text_col"]) or "").strip():
            columns = failed_columns("empty", config)
        else:
            try:
                answers, tokens = source(index, row)
                columns = result_columns(answers, config)
            except RowError as error:
                columns = failed_columns(f"error: {error}", config)
        done += 1
        if done % PROGRESS_EVERY == 0 or done == len(rows):
            print(f"{done}/{len(rows)}", file=sys.stderr)
        return {**row, **columns}, tokens

    pool = ThreadPoolExecutor(max_workers=workers)
    try:
        results = list(pool.map(classify, enumerate(rows)))
    finally:
        # 인증 오류로 멈출 때 대기 중인 수천 건이 계속 호출되지 않게 한다.
        pool.shutdown(cancel_futures=True)
    return [r for r, _ in results], sum(t for _, t in results)


def print_summary(out_rows, config: dict, cost: float, cost_kind: str) -> None:
    total = len(out_rows)
    auto = sum(1 for r in out_rows if not r["needs_review"])
    print(f"rows: {total}")
    print(f"auto-confirmed: {auto} ({100 * auto / total:.1f}%)   needs review: {total - auto}")
    print("labels:")
    for label, n, pct in common.label_distribution(out_rows):
        print(f"  {label:<24}{n:>7}  {pct:>5.1f}%")
    print(f"confidence (threshold {config['review_threshold']}):")
    for band, n, pct in common.confidence_bands(out_rows, config["review_threshold"]):
        print(f"  {band:<24}{n:>7}  {pct:>5.1f}%")
    print(f"cost ({cost_kind}): ${cost:.4f}")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--input", required=True)
    parser.add_argument("--config", required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--limit", type=int)
    parser.add_argument("--workers", type=int, default=16)
    parser.add_argument("--dry-run", action="store_true", help="API 없이 픽스처 결과로 출력 형식만 검증")
    parser.add_argument("--fixture", default=str(DEFAULT_FIXTURE), help="--dry-run이 읽을 batch 출력 CSV")
    args = parser.parse_args(argv)

    config = common.load_config(args.config)
    if "{{" in json.dumps(config["questions"]):
        raise SystemExit(f"{args.config} still has a {{{{...}}}} placeholder. Fill it in before running.")
    rows = common.read_csv(args.input)[: args.limit]
    if not rows:
        raise SystemExit(f"{args.input} has no rows")
    if config["text_col"] not in rows[0]:
        raise SystemExit(f'text_col "{config["text_col"]}" is not a column of {args.input}')
    fields = common.output_fields(list(rows[0]), config)

    source = fixture_source(args.fixture, config) if args.dry_run else jev_source(config)
    out_rows, input_tokens = classify_rows(rows, config, source, args.workers)

    out_path = Path(args.out)
    review_path = out_path.with_name(f"{out_path.stem}_review.csv")
    common.write_csv(out_path, out_rows, fields)
    # row는 output.csv의 1부터 세는 행 번호. 사람이 엑셀에서 정렬해도 package.py가 다시 합칠 수 있다.
    review_rows = [{REVIEW_ROW_FIELD: i, **r} for i, r in enumerate(out_rows, start=1) if r["needs_review"]]
    common.write_csv(review_path, review_rows, [REVIEW_ROW_FIELD, *fields])

    if args.dry_run:
        print_summary(out_rows, config, common.estimate_cost(rows, config), "estimate, dry-run")
    else:
        print_summary(out_rows, config, common.cost_of_tokens(input_tokens), "from API usage")
    print(f"wrote {out_path} and {review_path}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
