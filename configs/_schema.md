# config 형식

일감마다 `configs/`의 파일 하나를 `jobs/<일감>/config.json`으로 복사해 고친다. 원본은 1회차 초안이다.

```json
{
  "job_type": "product_taxonomy",
  "questions": [
    {
      "key": "category",
      "type": "choice",
      "instructions": "Which product category does this listing belong to",
      "criteria": {"electronics": "…", "other": "…"}
    }
  ],
  "text_col": "description",
  "context_cols": ["title"],
  "review_threshold": 0.75,
  "language": "en"
}
```

| 필드 | 필수 | 설명 |
|---|---|---|
| `job_type` | | 일감 유형 이름. 기록용 |
| `questions` | ✔ | 질문 배열. 몇 개든 행당 API 호출은 한 번 |
| `questions[].key` | ✔ | 질문 이름. 중복 불가. 질문이 둘 이상이면 출력에 `<key>_label`, `<key>_confidence` 컬럼이 생긴다 |
| `questions[].type` | | `choice`(기본) 또는 `score` |
| `questions[].instructions` | | 모델에게 묻는 질문 한두 문장 |
| `questions[].criteria` | ✔ | `choice`: `{라벨: 설명}` 객체. `score`: 0점부터 순서대로 쓴 설명 배열 |
| `text_col` | ✔ | 분류할 텍스트가 든 CSV 컬럼 |
| `context_cols` | | 판단에 꼭 필요한 보조 컬럼만. 많을수록 정확도가 떨어진다 |
| `review_threshold` | | 이 값 미만이면 검수 대상. 기본 0.75, 일감별 0.6~0.85 |
| `language` | | 기록용. 기본 `en` |

## 규칙

- `choice` 질문에 `other`가 없으면 로드할 때 자동으로 붙는다. 그래도 직접 쓰는 편이 낫다. 무엇이 `other`인지 예를 들어 줄 수 있다.
- criteria는 단어가 아니라 **문장**으로 쓴다. 헷갈리는 이웃 카테고리와의 경계를 그 문장 안에 적는다. 예: "A powered kitchen appliance belongs to home, not here."
- `diagnose.py`가 겹침 쌍을 보고하면 두 라벨에 걸치는 기사가 어느 쪽으로 가는지 **`instructions`에 우선순위 문장**으로 적고 다시 돌린다. 실측에서 가장 효과가 컸던 자리다(`bench/RESULTS.md`). 예: "taxes, budgets and trade disputes go to business even when a government is the actor." 주체(정부, 회사)가 아니라 주제로 가른다.
- 설명을 줄여 비용을 아끼려 하지 않는다. 실측에서 설명을 지우면 정확도가 1.75%p 떨어졌다.
- 데이터 형식에 기대는 규칙(출처 태그, 링크 모양)은 쓰지 않는다. 고객이 읽고 동의할 수 있는 문장만 규칙이다.
- `{{...}}` 자리 표시가 남아 있으면 `batch_classify.py`가 실행을 거부한다. `lead_qualify.json`의 `{{ICP_DESCRIPTION}}`이 그렇다.
- 첫 질문이 대표 질문이다. 출력의 `label`/`confidence`는 첫 질문의 값이다.
- 예전 단일 형식(`questions` 없이 최상위에 `instructions`/`criteria`)도 읽힌다. 질문 key는 `label`이 된다.
- 입력 CSV에 `label`, `confidence`, `needs_review`, `note`, `probs_json` 컬럼이 이미 있으면 실행을 거부한다. 컬럼 이름을 바꿔서 넣는다.
