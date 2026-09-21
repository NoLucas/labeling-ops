# labeling-ops 구현 계획

Jev(TypeSafe AI System One 모델)로 텍스트 분류·태깅 일감을 24시간 안에 납품하는 파이프라인.
이 문서는 Claude Code가 그대로 따라 구현하기 위한 명세다.

---

## 0. 목표와 범위

**목표**: 고객 CSV → 라벨 + 신뢰도 + 검토 플래그 + 진단 리포트 + 규칙서 + 서식 있는 XLSX → ZIP 한 개.
1만 건 기준 자동 처리 15분, 사람 작업(튜닝 + 검수) 2시간 이내.

**범위 안**
- CLI 도구 3개: `batch_classify.py`(있음), `diagnose.py`, `package.py`
- 일감 유형별 config JSON 5종
- 영어 응답 템플릿 5개
- 픽스처 기반 테스트 (실제 API 호출 없이 통과)

**범위 밖**
- 웹 UI, API 서버, 결제, 사용자 계정
- 이미지 라벨링, 자유 텍스트 값 추출
- Jev 외 모델 폴백 (2단계에서 고려)

---

## 1. 환경

```
Python 3.11+
pip install typesafe-sdk openpyxl
export TYPESAFE_API_KEY=sk-...
```

- 모델은 `jev-1.13.0`으로 고정. `jev-latest` 금지 (임계값 튜닝이 릴리스마다 흔들림)
- 엔드포인트 `POST https://api.typesafe.ai/v1/systemone` (SDK가 처리)
- 레이트리밋: 250k tok/s, 1,200 req/min. 429 시 SDK가 재시도
- 입력 100만 토큰당 $0.042, 출력 무료. 1만 건 ≈ $0.40

---

## 2. 저장소 구조

```
labeling-ops/
├── PLAN.md                    # 이 파일
├── README.md
├── requirements.txt
├── tools/
│   ├── batch_classify.py      # 있음 → 여기로 이동, 수정사항 §4.1
│   ├── diagnose.py            # 신규 §4.2
│   ├── package.py             # 신규 §4.3
│   ├── common.py              # 신규. config 로드, CSV IO, 비용 추정 공용
│   └── report_template.md     # 신규 §4.4
├── configs/
│   ├── _schema.md             # config 형식 설명
│   ├── product_taxonomy.json
│   ├── ticket_tagging.json
│   ├── sentiment_3.json
│   ├── lead_qualify.json
│   └── content_topic.json
├── replies/
│   ├── 1_inquiry.md
│   ├── 2_sample_delivered.md
│   ├── 3_taxonomy_question.md
│   ├── 4_delivered.md
│   └── 5_recurring_upsell.md
├── tests/
│   ├── fixtures/
│   │   ├── sample_input.csv       # 60행, 3개 카테고리
│   │   ├── sample_config.json
│   │   └── sample_output.csv      # batch 결과 형식 고정용
│   ├── test_common.py
│   ├── test_diagnose.py
│   └── test_package.py
└── jobs/                      # .gitignore. 일감별 폴더
    └── YYYY-MM-DD_<client>/
        ├── input.csv
        ├── config.json
        ├── output.csv
        ├── output_review.csv
        ├── result.xlsx
        ├── report.md
        ├── rules.json
        ├── notes.md
        └── deliver.zip
```

기존 파일 두 개는 이미 작성돼 있다:
- `jev_batch_classify.py` → `tools/batch_classify.py`
- `eval_jev_korean.py` → 평가 전용. `tools/` 밖 `bench/`에 두거나 참고만. 파이프라인엔 안 씀

---

## 3. 데이터 계약

모든 도구가 같은 CSV 형식을 주고받는다. 이걸 깨면 안 된다.

### 3.1 batch 출력 (`output.csv`)

원본 컬럼 전부 유지 + 아래 4개 추가. 컬럼 순서: 원본 → 추가.

| 컬럼 | 타입 | 설명 |
|---|---|---|
| `label` | str | Choice 결과. 빈 문자열이면 실패 |
| `confidence` | float 3자리 | Jev confidence. 실패 시 빈 문자열 |
| `needs_review` | 0/1 | `confidence < threshold` 또는 `label == "other"` 또는 실패 |
| `note` | str | `""`, `"empty"`, `"error: ..."` |

다중 질문(config에 `questions` 배열)이면 질문마다 `<key>_label`, `<key>_confidence` 추가. `needs_review`는 **어느 하나라도** 임계값 미만이면 1.

### 3.2 review 완료 후 (`output_review.csv` 수정본)

사람이 엑셀에서 `label`을 고친 뒤 저장. `package.py`가 이걸 `output.csv`에 다시 합친다.
합칠 때 `reviewed` 컬럼 추가: 사람이 본 행은 1.

### 3.3 config JSON

```json
{
  "job_type": "product_taxonomy",
  "questions": [
    {
      "key": "category",
      "instructions": "Which product category does this listing belong to",
      "criteria": {
        "electronics": "Devices, appliances, computer accessories, cables",
        "apparel": "Clothing, footwear, bags, jewelry",
        "home": "Furniture, kitchen, bedding, decor, tools",
        "other": "Does not fit any category above"
      }
    }
  ],
  "text_col": "description",
  "context_cols": ["title", "brand"],
  "review_threshold": 0.75,
  "language": "en"
}
```

규칙:
- `questions[].criteria`에 `other` 없으면 로드 시 자동 추가
- `context_cols`는 판단에 필요한 것만. 많을수록 정확도가 떨어진다 (context rot)
- `review_threshold` 기본 0.75. 일감별 0.6~0.85
- 기존 단일 `instructions`/`criteria` 형식도 읽을 수 있게 하위 호환 (`questions`로 변환)

---

## 4. 도구 명세

### 4.1 `tools/batch_classify.py` (수정)

현재 파일에서 바꿀 것:
1. config를 `questions` 배열 형식으로 (§3.3). 단일 형식은 자동 변환
2. 다중 질문을 **한 번의 `system_one` 호출**로 보낸다. 질문은 병렬 평가라 10개여도 시간이 거의 안 는다. 절대 질문마다 따로 호출하지 말 것
3. 공용 로직(config 로드, CSV IO, 비용 추정)을 `common.py`로 분리
4. `--dry-run`: API 안 부르고 fixtures 결과로 출력 형식만 검증
5. 진행 출력은 stderr, 요약은 stdout

인터페이스:
```
python tools/batch_classify.py --input jobs/X/input.csv --config jobs/X/config.json \
    --out jobs/X/output.csv [--limit N] [--dry-run]
```
출력: `output.csv`, `output_review.csv`, stdout에 요약(총 건수, 자동 확정 비율, 라벨 분포, 신뢰도 구간, 추정 비용).

### 4.2 `tools/diagnose.py` (신규)

`output.csv`를 읽어 고객 카테고리 체계의 문제를 찾는다. **원가 0인 컨설팅**이고 재구매의 근거다.

Jev 응답의 `probabilities`(옵션별 확률)가 필요하므로 `batch_classify.py`가 `probs_json` 컬럼(JSON 문자열)을 추가 저장하도록 §4.1에 포함시킬 것. `package.py`는 최종 납품 CSV/XLSX에서 이 컬럼을 제거한다.

판정 규칙 3개:

| 규칙 | 조건 | 보고 문구 (영어) |
|---|---|---|
| 겹침 쌍 | 1위−2위 확률 < 0.20 인 행을 (1위,2위) 쌍별 집계. 상위 3쌍 | "`{a}` and `{b}` overlap: {n} rows sat between them. Consider clarifying the boundary." |
| 빈 카테고리 | 전체 배정의 < 1% | "`{c}` received {n} rows ({pct}%). Either rare in your data or defined too narrowly." |
| other 과다 | `other` ≥ 5% | "{pct}% of rows fit no category. Sample of 10 attached — a category may be missing." |

인터페이스:
```
python tools/diagnose.py --input jobs/X/output.csv --config jobs/X/config.json --out jobs/X/diagnosis.md
```
출력: `diagnosis.md` (report에 삽입됨). 문제 없으면 "No structural issues found in your taxonomy." 한 줄.

### 4.3 `tools/package.py` (신규)

납품 ZIP을 만든다.

단계:
1. `output_review.csv`(사람이 고친 것)를 `output.csv`에 합침. `reviewed=1` 표시. 합친 결과를 `final.csv`로
2. `result.xlsx` 생성 (openpyxl):
   - 시트 1 `Results`: final.csv 내용. 헤더 굵게, 틀 고정, 자동 필터
   - 조건부 서식: `confidence < threshold` 행 노랑(`FFF2CC`), `label == other` 빨강(`F8CECE`), `reviewed == 1` 초록(`E2F0D9`). 우선순위: 초록 > 빨강 > 노랑
   - 시트 2 `Summary`: 라벨 분포 표, 신뢰도 구간 표
   - `probs_json`, `note` 컬럼 제거
3. `report.md` 생성: `report_template.md`에 값 채움 (§4.4)
4. `rules.json` 생성: config에서 `questions`만 추출, 각 criteria 위에 `_comment`로 튜닝 메모(notes.md에서 가져옴, 없으면 생략)
5. `deliver.zip`: `result.xlsx`, `final.csv`(→ `result.csv`로 이름 변경), `report.md`, `rules.json`

인터페이스:
```
python tools/package.py --job jobs/X [--accuracy 0.94] [--hours 2.5]
```
`--accuracy`는 검수 샘플에서 사람이 잰 정확도. 없으면 리포트에 "n/a".

### 4.4 `tools/report_template.md`

```markdown
# Classification Report — {client}

**Delivered**: {date}  **Rows**: {total}  **Turnaround**: {hours}h

## Summary
- Auto-confirmed: {auto} rows ({auto_pct}%)
- Manually reviewed: {reviewed} rows ({reviewed_pct}%) — every row under {threshold} confidence
- Spot-check accuracy on reviewed sample: {accuracy}

## Label distribution
{label_table}

## Confidence bands
{band_table}

## Taxonomy diagnosis
{diagnosis}

## Method
A decision model classifies each row against your category definitions and returns a
calibrated confidence score. Rows below the threshold are checked by hand. The rule set
used is in `rules.json`; the same rules can be re-run on new data.

## Next
- Re-run on an updated taxonomy is free within 7 days.
- Recurring weekly runs on new rows available — same rules, same format.
```

### 4.5 `tools/common.py`

- `load_config(path) -> dict` (하위 호환 변환, other 자동 추가, 기본값)
- `read_csv(path) -> list[dict]`, `write_csv(path, rows, fields)` (utf-8-sig, BOM 처리)
- `estimate_cost(rows) -> float`
- `confidence_bands(rows, threshold) -> list[tuple]`
- `label_distribution(rows, key="label") -> list[tuple]`

---

## 5. config 5종 초기값

각 파일은 §3.3 형식. criteria는 **문장으로**, 경계를 명시. 아래는 1회차 초안이고 일감마다 튜닝한다.

### product_taxonomy.json
- category: electronics / apparel / home / beauty / sports / toys / grocery / other
- text_col `description`, context `["title"]`, threshold 0.75

### ticket_tagging.json
- category: billing / technical / account / shipping / feature_request / complaint / other
- urgency (Score): "Informational" / "Needs reply this week" / "Needs reply today" / "Service is down or money is stuck"
- text_col `body`, context `["subject"]`, threshold 0.7

### sentiment_3.json
- sentiment: positive / neutral / negative / mixed / other
- text_col `text`, threshold 0.8
- criteria에 명시: "Sarcasm counts as negative. A complaint with a resolved ending is mixed."

### lead_qualify.json
- fit: qualified / nurture / disqualified / other
- criteria에 고객 ICP를 넣는 자리 표시 `{{ICP_DESCRIPTION}}`. 일감마다 채움
- text_col `notes`, context `["company", "title"]`, threshold 0.8

### content_topic.json
- topic: 고객 제공. 기본 12개 (tech / business / politics / sports / health / science / entertainment / lifestyle / education / finance / travel / other)
- text_col `text`, context `["title"]`, threshold 0.7

Score 질문의 JSON 표현: `{"key": "urgency", "type": "score", "instructions": "...", "criteria": ["...", "...", "...", "..."]}`. `type` 생략 시 `choice`.

---

## 6. 응답 템플릿 (`replies/`)

전문 영어. 그대로 붙여넣기 가능하게. `{...}`만 채운다.

**1_inquiry.md**
> Thanks for reaching out! To give you a free sample: send me ~100 rows (CSV or Sheet) and your list of categories with a one-line description of each. I'll return labeled results with confidence scores within a few hours, no charge. If it looks right, we go for the full set.

**2_sample_delivered.md**
> Here's your sample (screenshot attached). Spot-check accuracy: {accuracy}%. Rows under {threshold} confidence are flagged yellow — those are the ones you'd want a human to glance at. One note on your categories: {one_diagnosis_line}. Ready to run the full {total} rows whenever you are — same format, delivered within 24h.

**3_taxonomy_question.md**
> Quick question before the full run. Rows like this one — "{example}" — fall between `{a}` and `{b}`. Which should win? A one-line rule from you makes the whole set cleaner.

**4_delivered.md**
> Delivered! {total} rows labeled. {reviewed} rows ({reviewed_pct}%) were under the confidence threshold and I checked those by hand. Attached: result.xlsx (flagged rows highlighted), result.csv, a short accuracy report, and rules.json — the exact rule set used, so you can see why each row landed where it did. Re-runs on an updated taxonomy are free for 7 days.

**5_recurring_upsell.md** (납품 3일 뒤)
> Hope the results are working out. If this data keeps coming in, I can run the same rules on new rows every Monday and send the same file format — ${price}/month, cancel anytime. Just say the word.

---

## 7. 테스트

실제 API 호출 없이 전부 통과해야 한다.

- `tests/fixtures/sample_output.csv`: batch 출력 형식의 정답. 60행, `probs_json` 포함
- `test_common.py`: config 하위 호환 변환, other 자동 추가, 밴드 계산
- `test_diagnose.py`: 픽스처로 겹침 쌍 1개, 빈 카테고리 1개, other 8%가 정확히 검출되는지
- `test_package.py`: review 합치기, xlsx 생성(파일 존재 + 시트 2개 + 조건부 서식 규칙 3개), report 치환에 `{` 남지 않는지, zip 안 파일 4개

`batch_classify.py`는 `--dry-run`으로 픽스처를 그대로 출력하는 경로만 테스트.

---

## 8. 작업 순서

각 단계는 완료 기준을 만족하면 끝. 다음 단계로 넘어가기 전에 커밋.

### Phase 1 — 골격 (반나절)
- [ ] 저장소 구조 생성, `requirements.txt`, `.gitignore`(jobs/, *.zip)
- [ ] `common.py` + `test_common.py`
- [ ] `batch_classify.py` 이동·수정 (§4.1). `--dry-run` 동작
- [ ] 픽스처 3개
- 완료 기준: `pytest` 통과, `batch_classify.py --dry-run`이 §3.1 형식 출력

### Phase 2 — 납품 도구 (하루)
- [ ] `report_template.md`
- [ ] `package.py` + `test_package.py`
- [ ] `diagnose.py` + `test_diagnose.py`
- 완료 기준: 픽스처로 `batch --dry-run → diagnose → package` 연속 실행 시 `deliver.zip` 생성, 열어서 xlsx 서식 확인

### Phase 3 — 자산 (반나절)
- [ ] `configs/` 5종 + `_schema.md`
- [ ] `replies/` 5개
- [ ] `README.md`: 일감 하나 처리하는 순서 10줄
- 완료 기준: 새 일감 폴더 만들고 README만 보고 끝까지 갈 수 있음

### Phase 4 — 실전 검증 (실제 API, 1회)
- [ ] 공개 영어 데이터 5,000건(리뷰 감정 또는 뉴스 주제)으로 end-to-end
- [ ] 소요 시간, 비용, 자동 확정 비율 기록 → 포트폴리오 숫자
- 완료 기준: `deliver.zip`을 고객에게 보내도 될 상태

---

## 9. Claude Code 작업 규칙

- API 키 없이도 테스트가 전부 통과해야 한다. 실제 호출은 Phase 4에서만
- 모델 문자열은 `common.py` 한 곳에만. 하드코딩 금지
- Jev는 텍스트만, 생성 불가, 산술·날짜 불가. 그런 기능을 넣으려 하지 말 것
- 질문 여러 개는 반드시 한 호출에. 호출 수를 늘리는 구조가 보이면 잘못된 것
- `other` 없는 criteria를 만들지 말 것
- 정확도·비용 수치를 코드 주석이나 README에 단정적으로 쓰지 말 것. 실측값만
- 출력 CSV는 `utf-8-sig`. 엑셀에서 바로 열려야 한다
- 한국어 주석, 영어 납품물

---

## 10. 다음 단계 (이 계획 밖)

- GPT 폴백 경로 (Jev 장애 시)
- 계층 분류 (카테고리 255개 초과 시 대분류→소분류)
- Google Sheets 직접 입출력
- 정기 실행 스케줄러
