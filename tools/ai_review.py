"""검수 대상 행을 사람 대신 Claude가 다시 판정한다. output_review.csv의 label을 고쳐 쓴다.

python tools/ai_review.py --job jobs/X [--examples jobs/X/examples.csv] [--model claude-opus-5] [--workers 4] [--limit N]

Jev와 다른 모델이 규칙서를 읽고 판정하므로, Jev가 확신 없이 틀린 행을 잡는다. 그 뒤 package.py --reviewer ai.
examples.csv는 고객이 직접 라벨한 행이다. text_col(과 context_cols)에 더해 질문 key 이름의 컬럼(질문이 하나면 label도 됨)이 있으면 된다.
실측에서 30행이 납품 정확도를 0.5%p 올렸다. 진단이 뽑은 혼동 쌍에 해당하는 행일수록 좋다.
"""

from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path

import common

MODEL = "claude-opus-5"
EFFORT = "medium"
MAX_TOKENS = 2048
PROGRESS_EVERY = 50
USD_PER_MILLION = {"input": 5.0, "cache_read": 0.5, "cache_write": 6.25, "output": 25.0}


@dataclass(frozen=True)
class Verdict:
    labels: dict[str, str]  # 질문 key → 최종 라벨
    reason: str


def reviewable_questions(config: dict) -> list[tuple]:
    """Claude가 다시 판정할 (question, 라벨 컬럼). score 질문은 카테고리가 아니라 그대로 둔다."""
    return [(q, label_col) for q, label_col, _ in common.answer_fields(config) if q["type"] == "choice"]


def rubric(config: dict, examples=()) -> str:
    """examples: 고객이 직접 라벨한 (행 dict, {질문 key: 라벨}) 목록. 관례를 배우는 데 쓴다."""
    parts = ["You are the second reviewer for a text labeling job. A first model already labeled each row and was "
             "unsure. Read the rule set, then give the final label for each question. Choose exactly one of the "
             "listed labels. Use the escape label only when no other label fits. Keep the reason to one sentence."]
    for q, _ in reviewable_questions(config):
        parts.append(f'\n## Question "{q["key"]}"\n{q.get("instructions") or ""}\nLabels:')
        parts += [f"- {label}: {desc}" for label, desc in q["criteria"].items()]
    if examples:
        parts.append("\n## Rows the customer labeled by hand\nFollow these conventions when a rule is ambiguous.")
        for row, labels in examples:
            state = {col: row.get(col) or "" for col in [config["text_col"], *config["context_cols"]]}
            parts.append(f"- {json.dumps(state, ensure_ascii=False)} -> {json.dumps(labels)}")
    return "\n".join(parts)


def schema(config: dict) -> dict:
    props = {q["key"]: {"type": "string", "enum": list(q["criteria"])} for q, _ in reviewable_questions(config)}
    props["reason"] = {"type": "string"}
    return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}


def row_prompt(row: dict, config: dict) -> str:
    state = {col: row.get(col) or "" for col in [config["text_col"], *config["context_cols"]]}
    first = {q["key"]: {"label": row[label_col], "probabilities": json.loads(row.get(common.PROBS_FIELD) or "{}").get(q["key"])}
             for q, label_col in reviewable_questions(config)}
    return f"Row:\n{json.dumps(state, ensure_ascii=False, indent=1)}\n\nFirst model's answer:\n{json.dumps(first, ensure_ascii=False)}"


def load_examples(path, config: dict) -> list[tuple]:
    rows = common.read_csv(path)
    keys = [q["key"] for q, _ in reviewable_questions(config)]
    out = []
    for row in rows:
        labels = {}
        for key in keys:
            value = row.get(key) or (row.get("label") if len(keys) == 1 else "")
            if value:
                labels[key] = value.strip()
        if labels and (row.get(config["text_col"]) or "").strip():
            out.append((row, labels))
    if not out:
        raise SystemExit(f"{path}: no usable examples. Need {config['text_col']} plus a label column ({', '.join(keys)} or label).")
    return out


def claude_reviewer(config: dict, model: str = MODEL, examples=(), effort: str = EFFORT):
    """행 하나를 판정하는 함수와, 누적 비용(USD)을 돌려주는 함수를 만든다."""
    import anthropic

    common.load_env()
    client = anthropic.Anthropic()
    system = [{"type": "text", "text": rubric(config, examples), "cache_control": {"type": "ephemeral"}}]
    fmt = {"type": "json_schema", "schema": schema(config)}
    usage = {"input": 0, "cache_read": 0, "cache_write": 0, "output": 0}

    def review(row: dict, extra: str = "") -> Verdict:
        response = client.messages.create(
            model=model, max_tokens=MAX_TOKENS, system=system,
            output_config={"effort": effort, "format": fmt},
            messages=[{"role": "user", "content": row_prompt(row, config) + extra}],
        )
        usage["input"] += response.usage.input_tokens
        usage["cache_read"] += response.usage.cache_read_input_tokens or 0
        usage["cache_write"] += response.usage.cache_creation_input_tokens or 0
        usage["output"] += response.usage.output_tokens
        if response.stop_reason != "end_turn":
            raise RuntimeError(f"unexpected stop_reason {response.stop_reason}")
        data = json.loads(next(b.text for b in response.content if b.type == "text"))
        return Verdict({k: v for k, v in data.items() if k != "reason"}, data["reason"])

    def cost() -> float:
        return sum(usage[k] / 1_000_000 * USD_PER_MILLION[k] for k in usage)

    return review, cost


def review_rows(rows, config: dict, reviewer, workers: int) -> list[dict]:
    """label 컬럼을 판정 결과로 바꾼 행 목록. reviewer_reason과 reviewer_changed 컬럼이 붙는다."""
    questions = reviewable_questions(config)
    primary_col = questions[0][1] if questions else None
    done = 0

    def one(row):
        nonlocal done
        out = dict(row)
        try:
            verdict = reviewer(row)
        except Exception as error:  # 한 행의 실패는 그 행만 첫 모델의 라벨로 남긴다
            verdict = Verdict({q["key"]: row[label_col] for q, label_col in questions}, f"error: {error}")
        for q, label_col in questions:
            out[label_col] = verdict.labels[q["key"]]
        if primary_col and primary_col != "label":
            out["label"] = out[primary_col]
        out["reviewer_changed"] = int(any(out[c] != row[c] for _, c in questions))
        out["reviewer_reason"] = verdict.reason
        done += 1
        if done % PROGRESS_EVERY == 0 or done == len(rows):
            print(f"{done}/{len(rows)}", file=sys.stderr)
        return out

    with ThreadPoolExecutor(max_workers=workers) as pool:
        return list(pool.map(one, rows))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--job", required=True)
    parser.add_argument("--examples", help="고객이 직접 라벨한 행 CSV. 없으면 job/examples.csv가 있을 때 자동으로 쓴다")
    parser.add_argument("--model", default=MODEL)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--limit", type=int)
    args = parser.parse_args(argv)

    job = Path(args.job)
    config = common.load_config(job / "config.json")
    examples_path = args.examples or (job / "examples.csv" if (job / "examples.csv").exists() else None)
    examples = load_examples(examples_path, config) if examples_path else []
    path = job / "output_review.csv"
    rows = common.read_csv(path)[: args.limit]
    if not rows:
        raise SystemExit(f"{path} has no rows to review")
    if "reviewer_reason" in rows[0]:
        raise SystemExit(f"{path} was already reviewed by a model")
    reviewer, cost = claude_reviewer(config, args.model, examples)
    reviewed = review_rows(rows, config, reviewer, args.workers)
    fields = [*rows[0], "reviewer_changed", "reviewer_reason"]
    common.write_csv(path, reviewed, fields)
    changed = sum(r["reviewer_changed"] for r in reviewed)
    print(f"reviewed: {len(reviewed)}   labels changed: {changed}   examples: {len(examples)}   cost: ${cost():.4f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
