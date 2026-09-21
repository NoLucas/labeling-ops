# Classification Report — {client}

**Delivered**: {date}  **Rows**: {total}  **Turnaround**: {hours}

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
