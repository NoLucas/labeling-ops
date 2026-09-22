# labeling-ops

고객 CSV를 Jev(TypeSafe AI System One)로 분류해 ZIP 하나로 납품하는 도구 모음. 설계는 [PLAN.md](PLAN.md), config 형식은 [configs/_schema.md](configs/_schema.md).

## 준비 (한 번)

```bash
pip install -r requirements.txt
export TYPESAFE_API_KEY=sk-...
python -m pytest
```

테스트는 API 키 없이 통과한다. 키는 환경 변수 대신 저장소 루트의 `.env`(`TYPESAFE_API_KEY=...`, gitignore됨)에 둬도 된다. 환경 변수가 있으면 그쪽이 이긴다.

## 일감 하나 처리하기

아래에서 `J=jobs/2026-09-21_acme` 라고 하자. 폴더 이름의 날짜 뒤 부분(`acme`)이 리포트의 고객 이름이 된다.

1. `mkdir -p $J` 하고 고객 파일을 `$J/input.csv`로 저장한다. 엑셀 파일이면 CSV UTF-8로 내보낸다.
2. 유형에 맞는 초안을 복사한다: `cp configs/product_taxonomy.json $J/config.json`. `text_col`, `context_cols`를 고객 컬럼 이름에 맞추고 criteria를 고객 카테고리로 바꾼다.
3. 100건만 먼저 돌린다: `python tools/batch_classify.py --input $J/input.csv --config $J/config.json --out $J/output.csv --limit 100`
4. `python tools/diagnose.py --input $J/output.csv --config $J/config.json --out $J/diagnosis.md` 를 돌리고 `diagnosis.md`를 읽는다. 겹침 쌍이 나오면 `instructions`에 우선순위 문장을 추가하고(`configs/_schema.md`), 고객이 정해야 하는 경계면 `replies/3_taxonomy_question.md`로 묻는다. 고친 이유는 `$J/notes.md`에 `## <질문 key>` 제목 아래 적는다.
5. 3~4를 요약 출력의 자동 확정 비율과 진단이 납득될 때까지 반복한다. 무료 샘플 단계라면 여기서 `python tools/package.py --job $J --no-review`로 포장해 `replies/2_sample_delivered.md`와 함께 보낸다.
6. 전체를 돌린다: 3번 명령에서 `--limit`을 뺀다. 끝나면 4번의 diagnose를 한 번 더 돌려 `diagnosis.md`를 전체 기준으로 갱신한다.
7. 검수. 사람이 하면 `$J/output_review.csv`를 엑셀로 열어 `label` 컬럼을 고친다. 사람 없이 하려면 `python tools/ai_review.py --job $J`가 같은 파일의 `label`을 Claude로 다시 판정해 쓴다(`.env`에 `ANTHROPIC_API_KEY` 필요). 고객이 직접 라벨한 행이 있으면 `$J/examples.csv`(text_col + `label` 컬럼)로 두면 자동으로 예시로 쓴다. 실측에서 30행이 0.5%p를 올렸다. 그 경우 9번에 `--reviewer ai`를 붙인다. 사람이 할 때는 맞으면 그대로 두고 틀리면 고친다. `row` 컬럼은 건드리지 않는다. 정렬·필터는 자유. CSV UTF-8로 같은 이름에 저장한다.
8. 자동 확정된 행에서 50~100건을 뽑아 눈으로 보고 맞은 비율을 잰다. 이 값이 `--accuracy`다.
9. `python tools/package.py --job $J --accuracy 0.94 --hours 2.5` → `$J/deliver.zip`. `result.xlsx`를 열어 검수한 행이 초록인지, `report.md`에 `{`가 남지 않았는지 본다.
10. `deliver.zip`을 `replies/4_delivered.md`와 함께 보낸다. 3일 뒤 `replies/5_recurring_upsell.md`.

API 없이 흐름만 확인하려면 픽스처로 돌린다:

```bash
J=jobs/2026-01-01_demo; mkdir -p $J
cp tests/fixtures/sample_input.csv $J/input.csv; cp tests/fixtures/sample_config.json $J/config.json
python tools/batch_classify.py --input $J/input.csv --config $J/config.json --out $J/output.csv --dry-run
python tools/diagnose.py --input $J/output.csv --config $J/config.json --out $J/diagnosis.md
python tools/package.py --job $J
```

`--dry-run`은 픽스처의 결과를 행 순서대로 재생한다. 그래서 질문 key가 픽스처와 같은 config(`category`)에서만 동작한다.

## 파일이 하는 일

| 파일 | 만드는 것 |
|---|---|
| `tools/batch_classify.py` | `output.csv`(전체), `output_review.csv`(검수 대상 + `row` 번호). 요약은 stdout, 진행은 stderr |
| `tools/diagnose.py` | `diagnosis.md`. 겹침 쌍, 빈 카테고리, `other` 과다 |
| `tools/ai_review.py` | `output_review.csv`의 `label`을 Claude로 재판정. `reviewer_changed`, `reviewer_reason` 컬럼 추가 |
| `tools/package.py` | `final.csv`, `result.xlsx`, `report.md`, `rules.json`, `deliver.zip` |
| `tools/common.py` | config 정규화, 컬럼 계약, CSV IO, 비용 추정. 모델 문자열은 여기에만 있다 |
| `configs/` | 일감 유형별 초안 5종 |
| `replies/` | 고객 응답 5개. `{...}`만 채워 붙여넣는다 |

## 응답 템플릿을 쓰는 시점

| 파일 | 시점 | 채울 값의 출처 |
|---|---|---|
| `1_inquiry.md` | 첫 문의 | 없음 |
| `2_sample_delivered.md` | 샘플 100건 납품 | `report.md`, `diagnosis.md`의 한 줄 |
| `3_taxonomy_question.md` | 전체 실행 전, 겹침 쌍이 있을 때 | `diagnosis.md`의 쌍, `output_review.csv`의 예시 행 |
| `4_delivered.md` | 납품 | `report.md`의 Summary |
| `5_recurring_upsell.md` | 납품 3일 뒤 | 가격 |

## 알아둘 것

- 검수는 `output_review.csv`에 있는 행 전부를 본 것으로 친다. 안 보고 포장하면 리포트가 거짓말을 한다. 검수 없이 보낼 때는 `--no-review`.
- 입력 CSV에 `label` 같은 결과 컬럼 이름이 이미 있으면 실행을 거부한다. 컬럼 이름을 바꾼다.
- 인증 오류는 전체를 멈춘다. 그 밖의 API 오류는 그 행만 `note`에 `error: ...`로 남고 검수 대상이 된다.
- Jev는 텍스트 분류만 한다. 값 추출, 요약, 산술, 날짜 계산은 이 파이프라인의 일이 아니다.
- 소요 시간, 비용, 정확도 실측값은 [bench/RESULTS.md](bench/RESULTS.md). 정답이 있는 데이터로 다시 잴 때는 `bench/score.py`, 임계값을 고를 때는 `bench/threshold_sweep.py`, config 변형을 비교할 때는 `bench/experiment.py`.
- 100건 표본의 정확도는 전체보다 높게 나올 수 있다(실측에서 5%p 차이). 샘플 수치를 전체에 대한 약속으로 쓰지 않는다.
