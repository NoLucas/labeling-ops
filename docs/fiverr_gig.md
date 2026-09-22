# Fiverr gig 초안 (2026-09-22)

수치는 bench/RESULTS.md의 실측값만 쓴다. 첫 실제 고객 데이터 뒤에 갱신한다.

## Title
I will classify and tag your text data in 24 hours with confidence scores

Category: Data > Data Processing > Data Annotation / Labeling
Tags: text classification, data labeling, product categorization, support ticket tagging, sentiment analysis

## Packages

| | Basic | Standard | Premium |
|---|---|---|---|
| Name | Up to 1,000 rows | Up to 5,000 rows | Up to 10,000 rows |
| Description | Labels + confidence scores + flagged-row XLSX. 1 question, up to 10 categories. | Everything in Basic + taxonomy diagnosis report + reusable rule set (JSON). | Everything in Standard + 2 questions per row (e.g. category + urgency) + free re-run within 7 days. |
| Delivery | 1 day | 1 day | 2 days |
| Revisions | 1 | 2 | Unlimited |
| Price | $35 | $120 | $220 |

Extras: extra 1,000 rows +$20; extra question per row +$40; weekly recurring run custom offer from $100/month. Free 100-row sample via message.

## Description
Send me a CSV or Google Sheet and your list of categories. You get it back within 24 hours, labeled, with a confidence score on every row.

WHAT YOU RECEIVE
• result.xlsx – every row labeled; rows the model was unsure about are highlighted so you know exactly where to look
• result.csv – same data, ready for import
• report.md – label distribution, confidence bands, and a short diagnosis of your category list (overlapping categories, categories that never fire, rows that fit nothing)
• rules.json – the exact rule set used, so the same rules can be re-run on new data

HOW IT WORKS
A decision model classifies every row against your category definitions and returns a calibrated confidence score. The lowest-confidence rows are re-judged by a second, independent model. Rows that stay uncertain are flagged, not hidden.

MEASURED, NOT CLAIMED
On public benchmarks: 99% delivered accuracy on customer-support requests, 94% on marketplace product listings (18 categories). I measure accuracy against your own spot-check sample and put the number in the report. If a category boundary in your data is unclear, I ask you one question before the full run instead of guessing.

GOOD FOR
Product catalog categorization • support ticket tagging • review sentiment • lead qualification • content topics. English text. Up to 250 categories.

NOT FOR
Images, audio, free-text extraction, or anything needing legal or medical judgment.

Free 100-row sample before you order – just message me.

## Requirements
1. Your data as CSV, XLSX, or a Google Sheet link. One row per item, with a header row.
2. Which column holds the text to classify (and any column that gives useful context, such as a title).
3. Your category list with a one-line description of each. If you don't have descriptions, I'll draft them and send them for approval.
4. Optional: 20–50 rows you have already labeled by hand. I use them to measure accuracy on your data.

## FAQ
How accurate is it? — It depends on how clear your categories are. On public benchmarks I measured 99% on support requests and 94% on product listings. Your report shows the accuracy measured on your own spot-check rows, not a marketing number.
What happens to rows the model isn't sure about? — They are re-checked by a second model, and if still uncertain they are highlighted in the XLSX. You always know which rows to glance at.
Can I re-run with updated categories? — Standard and Premium include a free re-run within 7 days. After that, each re-run is priced as a new order at the same tier.
Do you support languages other than English? — English only for now.
Is my data stored? — Your files are deleted from my machine 7 days after delivery.

## 운영 메모
- "second, independent model"은 tools/ai_review.py. 사람 검수라고 쓰지 않는다.
- Fiverr의 AI 사용 표시 항목은 켠다.
- 삭제 7일 약속을 지키려면 납품 후 jobs/<일감> 폴더를 지운다.
- gig 이미지: xlsx 강조 행 스크린샷, 리포트 스크린샷, 벤치마크 표.
