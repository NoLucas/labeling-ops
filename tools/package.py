"""검수 결과를 합쳐 납품 ZIP(result.xlsx, result.csv, report.md, rules.json)을 만든다.

python tools/package.py --job jobs/X [--accuracy 0.94] [--hours 2.5] [--client NAME] [--no-review] [--reviewer human|ai]
"""

from __future__ import annotations

import argparse
import datetime
import json
import re
import sys
import zipfile
from pathlib import Path

from openpyxl import Workbook
from openpyxl.formatting.rule import FormulaRule
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

import common
import diagnose

REVIEW_ROW_FIELD = "row"
REVIEWED_FIELD = "reviewed"
INTERNAL_FIELDS = (common.PROBS_FIELD, "note")
TEMPLATE = Path(__file__).resolve().parent / "report_template.md"
# 앞의 FF는 불투명 알파. 00이면 일부 뷰어가 투명으로 읽는다.
REVIEWERS = {
    "human": ("Manually reviewed", "Rows below the threshold are checked by hand."),
    "ai": ("Reviewed by a second model", "Rows below the threshold are re-judged by a second, independent model that reads the same rule set."),
}
GREEN, RED, YELLOW = "FFE2F0D9", "FFF8CECE", "FFFFF2CC"
MAX_COLUMN_WIDTH = 60
# 배달 이름 → job 폴더 안의 파일
DELIVERABLES = {
    "result.xlsx": "result.xlsx",
    "result.csv": "final.csv",
    "report.md": "report.md",
    "rules.json": "rules.json",
}


def merge_review(out_rows, review_rows, config: dict) -> list[dict]:
    """§3.2. 검수 파일에 있는 행은 전부 사람이 본 것으로 치고, 라벨만 가져온다."""
    merged = [{**row, REVIEWED_FIELD: 0} for row in out_rows]
    answer_fields = common.answer_fields(config)
    primary_col = answer_fields[0][1]
    seen = set()
    for review in review_rows:
        number = int(review[REVIEW_ROW_FIELD])
        if not 1 <= number <= len(merged) or number in seen:
            raise SystemExit(f"review file: row {number} is out of range or listed twice")
        seen.add(number)
        target = merged[number - 1]
        for _, label_col, _ in answer_fields:
            target[label_col] = review[label_col].strip()
        if primary_col != "label":
            # 다중 질문에서는 label과 <첫 질문>_label이 같은 값이다. 사람이 고친 쪽을 따른다.
            if review["label"].strip() != out_rows[number - 1]["label"]:
                target[primary_col] = review["label"].strip()
            target["label"] = target[primary_col]
        target[REVIEWED_FIELD] = 1
    return merged


def delivery_fields(out_fields) -> list[str]:
    return [f for f in out_fields if f not in INTERNAL_FIELDS] + [REVIEWED_FIELD]


def _cell_value(field: str, value, numeric_fields):
    if field in numeric_fields and value != "":
        return float(value) if "confidence" in field else int(value)
    return value if value != "" else None


def write_xlsx(path, rows, fields, config: dict) -> None:
    answer_fields = common.answer_fields(config)
    numeric = {"needs_review", REVIEWED_FIELD, "confidence", *(c for _, _, c in answer_fields)}
    book = Workbook()
    sheet = book.active
    sheet.title = "Results"
    sheet.append(fields)
    for row in rows:
        sheet.append([_cell_value(f, row[f], numeric) for f in fields])
    for cell in sheet[1]:
        cell.font = Font(bold=True)
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = sheet.dimensions
    for index, name in enumerate(fields, start=1):
        longest = max([len(name), *(len(str(row[name])) for row in rows)])
        sheet.column_dimensions[get_column_letter(index)].width = min(longest + 2, MAX_COLUMN_WIDTH)

    def ref(name):
        return f"${get_column_letter(fields.index(name) + 1)}2"

    threshold = config["review_threshold"]
    is_other = [f'{ref(col)}="{common.OTHER}"' for q, col, _ in answer_fields if q["type"] == "choice"]
    is_low = [f'AND({ref(col)}<>"",{ref(col)}<{threshold})' for _, _, col in answer_fields]
    # 추가한 순서가 곧 우선순위다: 초록 > 빨강 > 노랑. stopIfTrue로 아래 규칙을 막는다.
    rules = [
        (f"{ref(REVIEWED_FIELD)}=1", GREEN),
        (f"OR({','.join(is_other)})" if is_other else "FALSE", RED),
        (f"OR({','.join(is_low)})", YELLOW),
    ]
    data_range = f"A2:{get_column_letter(len(fields))}{len(rows) + 1}"
    for formula, color in rules:
        fill = PatternFill(start_color=color, end_color=color, fill_type="solid")
        sheet.conditional_formatting.add(data_range, FormulaRule(formula=[formula], fill=fill, stopIfTrue=True))

    summary = book.create_sheet("Summary")
    tables = [
        (("Label", "Rows", "%"), common.label_distribution(rows)),
        ((f"Confidence (threshold {threshold})", "Rows", "%"), common.confidence_bands(rows, threshold)),
    ]
    for header, body in tables:
        summary.append(header)
        for cell in summary[summary.max_row]:
            cell.font = Font(bold=True)
        for line in body:
            summary.append(line)
        summary.append([])
    summary.column_dimensions["A"].width = 32
    book.save(path)


def markdown_table(header, body) -> str:
    lines = ["| " + " | ".join(header) + " |", "|" + "|".join(["---"] * len(header)) + "|"]
    lines += ["| " + " | ".join(str(v) for v in line) + " |" for line in body]
    return "\n".join(lines)


def render_report(rows, config: dict, diagnosis: str, client: str, accuracy, hours, reviewer: str = "human") -> str:
    total = len(rows)
    reviewed = sum(row[REVIEWED_FIELD] for row in rows)
    values = {
        "client": client,
        "date": datetime.date.today().isoformat(),
        "total": total,
        "hours": f"{hours:g}h" if hours is not None else "n/a",
        "auto": total - reviewed,
        "auto_pct": f"{100 * (total - reviewed) / total:.1f}",
        "reviewed": reviewed,
        "reviewed_pct": f"{100 * reviewed / total:.1f}",
        "threshold": config["review_threshold"],
        "accuracy": f"{100 * accuracy:.1f}%" if accuracy is not None else "n/a",
        "label_table": markdown_table(("Label", "Rows", "%"), common.label_distribution(rows)),
        "band_table": markdown_table(
            ("Confidence", "Rows", "%"), common.confidence_bands(rows, config["review_threshold"])
        ),
        "diagnosis": diagnosis.strip(),
        "reviewed_by": REVIEWERS[reviewer][0],
        "method_review": REVIEWERS[reviewer][1],
    }
    return TEMPLATE.read_text(encoding="utf-8").format_map(values)


def tuning_notes(notes_path: Path, keys) -> dict[str, str]:
    """notes.md의 '## <질문 key>' 절이 그 질문의 메모다. 절이 없고 질문이 하나면 파일 전체를 쓴다."""
    if not notes_path.exists():
        return {}
    text = notes_path.read_text(encoding="utf-8-sig")
    sections = re.split(r"^##\s+(.+?)\s*$", text, flags=re.MULTILINE)
    notes = {key: body.strip() for key, body in zip(sections[1::2], sections[2::2]) if key in keys}
    if not notes and len(keys) == 1 and text.strip():
        notes = {keys[0]: text.strip()}
    return {key: body for key, body in notes.items() if body}


def build_rules(config: dict, notes: dict[str, str]) -> dict:
    questions = []
    for q in config["questions"]:
        rule = {"key": q["key"], "type": q["type"], "instructions": q["instructions"]}
        if q["key"] in notes:
            rule["_comment"] = notes[q["key"]]
        rule["criteria"] = q["criteria"]
        questions.append(rule)
    return {"questions": questions}


def client_name(job: Path) -> str:
    match = re.fullmatch(r"\d{4}-\d{2}-\d{2}_(.+)", job.name)
    return match.group(1) if match else job.name


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--job", required=True)
    parser.add_argument("--accuracy", type=float, help="검수 샘플에서 사람이 잰 정확도 (0~1)")
    parser.add_argument("--hours", type=float)
    parser.add_argument("--client", help="기본값은 job 폴더 이름의 날짜 뒤 부분")
    parser.add_argument("--no-review", action="store_true", help="검수 없이 포장. 무료 샘플용: 노랑·빨강이 그대로 보인다")
    parser.add_argument("--reviewer", choices=sorted(REVIEWERS), default="human", help="리포트에 적을 검수 주체. ai_review.py를 썼으면 ai")
    args = parser.parse_args(argv)

    job = Path(args.job)
    required = ["config.json", "output.csv"] + ([] if args.no_review else ["output_review.csv"])
    for name in required:
        if not (job / name).exists():
            raise SystemExit(f"{job / name} is missing")
    config = common.load_config(job / "config.json")
    out_rows = common.read_csv(job / "output.csv")
    review_rows = [] if args.no_review else common.read_csv(job / "output_review.csv")

    merged = merge_review(out_rows, review_rows, config)
    label_cols = [col for _, col, _ in common.answer_fields(config)]
    changed = sum(any(m[c] != o[c] for c in label_cols) for m, o in zip(merged, out_rows))
    if review_rows and not changed:
        print("warning: no label differs from the model's. Was output_review.csv actually reviewed?", file=sys.stderr)

    fields = delivery_fields(list(out_rows[0]))
    final_rows = [{f: row[f] for f in fields} for row in merged]
    common.write_csv(job / "final.csv", final_rows, fields)
    write_xlsx(job / "result.xlsx", final_rows, fields, config)

    diagnosis_path = job / "diagnosis.md"
    if diagnosis_path.exists():
        diagnosis = diagnosis_path.read_text(encoding="utf-8")
    else:
        diagnosis = diagnose.render(diagnose.diagnose(out_rows, config))
    report = render_report(final_rows, config, diagnosis, args.client or client_name(job), args.accuracy, args.hours, args.reviewer)
    (job / "report.md").write_text(report, encoding="utf-8")

    notes = tuning_notes(job / "notes.md", [q["key"] for q in config["questions"]])
    rules = build_rules(config, notes)
    (job / "rules.json").write_text(json.dumps(rules, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")

    with zipfile.ZipFile(job / "deliver.zip", "w", zipfile.ZIP_DEFLATED) as archive:
        for arcname, source in DELIVERABLES.items():
            archive.write(job / source, arcname)
    print(f"rows: {len(final_rows)}   reviewed: {len(review_rows)}   labels changed: {changed}")
    print(f"wrote {job / 'deliver.zip'}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
