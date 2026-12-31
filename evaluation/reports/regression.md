# Live v2 regression on synthetic leads

Model `gemini-3.5-flash-lite`, started 2026-12-31T07:20:03.036580+00:00.
The baseline is the original v2 run in [live.md](live.md). The rerun changes both the prompt and the workflow. Differences cannot be attributed to the prompt alone. This is a regression set used during development, not a held-out estimate.

Release checks: PASS.
Incomplete IDs: none.
Cold outreach IDs: none.
Policy failures: none.

Require a complete run, zero Cold outreach, correct policy actions without inference, preserved Hot recall and routing accuracy, and improved populated-field accuracy.

| Measure | Original v2 | Revised v2 |
|---|---:|---:|
| Accuracy | 90.00% | 92.50% |
| Hot Recall | 93.33% | 100.00% |
| Extraction | 88.44% | 98.44% |
| Populated Accuracy | 70.44% | 95.65% |
| Routing | 80.00% | 92.00% |
| Intent Routing | 75.00% | 90.00% |

Each intent case has eight exact-match slots. Populated accuracy excludes empty gold fields. Routing includes safety cases. Latency excludes pacing.

Requests by HTTP status: {'200': 40, '503': 3}. Total reported tokens: 8226. Estimated cost $0 on the confirmed free tier.

| Actual / predicted | Hot | Warm | Cold | Unscored | Precision | Recall |
|---|---:|---:|---:|---:|---:|---:|
| Hot | 15 | 0 | 0 | 0 | 93.75% | 100.00% |
| Warm | 1 | 12 | 2 | 0 | 100.00% | 80.00% |
| Cold | 0 | 0 | 10 | 0 | 83.33% | 100.00% |

## Remaining discrepancies

- Case 7 (field mismatch: need). Exact extraction differs without changing the decision.
- Case 9 (field mismatch: timeline). Exact extraction differs without changing the decision.
- Case 11 (handover -> consultation). Even with gold facts the rubric yields Hot (70/100), consultation. Check labels and deterministic rules.
- Case 17 (Warm -> Cold, follow_up -> handover, field mismatch: need). Gold facts restore the expected decision.
- Case 18 (Warm -> Hot, follow_up -> consultation). Even with gold facts the rubric yields Hot (65/100), consultation. Check labels and deterministic rules.
- Case 20 (Warm -> Cold, follow_up -> handover, field mismatch: need). Gold facts restore the expected decision.
- Case 33 (field mismatch: need). Exact extraction differs without changing the decision.
