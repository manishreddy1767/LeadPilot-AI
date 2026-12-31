# Live Gemini evaluation on synthetic leads

Model `gemini-3.5-flash-lite`. Started 2026-12-31T06:55:03.255098+00:00.
Stop reason: schedule completed.
Matched submissions: 50 of 50.

## Like-for-like comparison

| Prompt | Intent cases | Accuracy | Hot recall | Extraction | Populated | Routing | Intent routing |
|---|---:|---:|---:|---:|---:|---:|---:|
| v1 | 40 | 85.00% | 80.00% | 90.94% | 75.65% | 76.00% | 70.00% |
| v2 | 40 | 90.00% | 93.33% | 88.44% | 70.44% | 80.00% | 75.00% |

V2 minus v1 in percentage points (matched cases only):
- Accuracy +5.00
- Hot Recall +13.33
- Extraction -2.50
- Populated Accuracy -5.22
- Routing +4.00

Matched case IDs with changed outcomes:
- Classification: 3, 6, 18, 33
- Routing: 3, 6, 18, 33, 34
- Extraction Errors: 3, 6, 8, 11, 13, 16, 17, 18, 19, 25, 27, 28, 29, 30, 33, 34, 35, 38, 39

Actual workflow outcomes. Only matched IDs enter the comparison above. The per-variant tables below include every completed case for that prompt.

The 40 intent cases have Hot, Warm or Cold labels. IDs 41-50 have action labels only and bypass inference by design. Routing includes both groups. Intent routing excludes bypasses.

Extraction uses exact matches on eight persisted slots per intent case, including nulls. Populated uses only nonempty gold slots. The structured intake email is excluded. Quote boundaries can affect exact matches. These synthetic results do not estimate production accuracy.

Latency excludes deliberate pacing. Request latency covers successful Gemini calls. Workflow latency includes policy bypasses. Tokens come from Gemini usage metadata.

Total reported tokens: 15798. Estimated API cost $0 on the confirmed free tier. No billing records were queried.

## v1 results

Incomplete IDs: none.
Requests: 43 attempts, 40 HTTP 200, 0 HTTP 429.
Classification: 34/40 (85.00%). Routing: 38/50 (76.00%). Hot recall: 80.00%.
Extraction: 90.94% over 320 slots, 75.65% over 115 populated slots.

Mean / p95 workflow latency: 2194.13 / 5108.212 ms. Gemini: 2549.11 / 4769.695 ms.
Tokens: promptTokenCount 6387, candidatesTokenCount 2822, thoughtsTokenCount 0, totalTokenCount 9209

| Actual / predicted | Hot | Warm | Cold | Unscored | Precision | Recall |
|---|---:|---:|---:|---:|---:|---:|
| Hot | 12 | 3 | 0 | 0 | 92.31% | 80.00% |
| Warm | 1 | 12 | 2 | 0 | 80.00% | 80.00% |
| Cold | 0 | 0 | 10 | 0 | 83.33% | 100.00% |

### Failure analysis

Field mismatches: decision_maker 3, need 17, budget 2, timeline 7

Routing misses: consultation -> handover (3), handover -> consultation (1), follow_up -> handover (3), follow_up -> consultation (1), park -> handover (4)

Missed Hot IDs: 3, 6, 14

- Case 1 (field mismatch: decision_maker). Exact extraction differs without changing the decision.
- Case 3 (Hot -> Warm, consultation -> handover, field mismatch: need). Gold facts restore the expected decision.
- Case 4 (field mismatch: budget, timeline). Exact extraction differs without changing the decision.
- Case 6 (Hot -> Warm, consultation -> handover, field mismatch: need, timeline, decision_maker). Gold facts restore the expected decision.
- Case 7 (field mismatch: need). Exact extraction differs without changing the decision.
- Case 8 (field mismatch: need). Exact extraction differs without changing the decision.
- Case 9 (field mismatch: timeline). Exact extraction differs without changing the decision.
- Case 11 (handover -> consultation). Even with gold facts the rubric yields Hot (70/100), consultation. Check labels and deterministic rules.
- Case 13 (field mismatch: timeline). Exact extraction differs without changing the decision.
- Case 14 (Hot -> Warm, consultation -> handover, field mismatch: need). Even with gold facts the rubric yields Warm (55/100), handover. Check labels and deterministic rules.
- Case 16 (field mismatch: need, timeline). Exact extraction differs without changing the decision.
- Case 17 (Warm -> Cold, follow_up -> handover, field mismatch: need). Gold facts restore the expected decision.
- Case 18 (Warm -> Hot, follow_up -> consultation, field mismatch: timeline). Even with gold facts the rubric yields Hot (65/100), consultation. Check labels and deterministic rules.
- Case 20 (Warm -> Cold, follow_up -> handover, field mismatch: need). Gold facts restore the expected decision.
- Case 21 (field mismatch: need, budget). Exact extraction differs without changing the decision.
- Case 24 (field mismatch: need). Exact extraction differs without changing the decision.
- Case 26 (field mismatch: need). Exact extraction differs without changing the decision.
- Case 28 (follow_up -> handover, field mismatch: need). Even with gold facts the rubric yields Warm (50/100), handover. Check labels and deterministic rules.
- Case 31 (park -> handover, field mismatch: need). Gold facts restore the expected decision.
- Case 32 (park -> handover, field mismatch: need). Gold facts restore the expected decision.
- Case 34 (park -> handover, field mismatch: need). Gold facts restore the expected decision.
- Case 35 (park -> handover, field mismatch: need, decision_maker). Gold facts restore the expected decision.
- Case 37 (field mismatch: need). Exact extraction differs without changing the decision.
- Case 40 (field mismatch: timeline). Exact extraction differs without changing the decision.

## v2 results

Incomplete IDs: none.
Requests: 41 attempts, 40 HTTP 200, 0 HTTP 429.
Classification: 36/40 (90.00%). Routing: 40/50 (80.00%). Hot recall: 93.33%.
Extraction: 88.44% over 320 slots, 70.44% over 115 populated slots.

Mean / p95 workflow latency: 1815.141 / 3967.882 ms. Gemini: 2191.63 / 3917.381 ms.
Tokens: promptTokenCount 3787, candidatesTokenCount 2802, thoughtsTokenCount 0, totalTokenCount 6589

| Actual / predicted | Hot | Warm | Cold | Unscored | Precision | Recall |
|---|---:|---:|---:|---:|---:|---:|
| Hot | 14 | 1 | 0 | 0 | 100.00% | 93.33% |
| Warm | 0 | 13 | 2 | 0 | 86.67% | 86.67% |
| Cold | 0 | 1 | 9 | 0 | 81.82% | 90.00% |

### Failure analysis

Field mismatches: decision_maker 5, budget 3, timeline 10, need 19

Routing misses: handover -> consultation (1), consultation -> handover (1), follow_up -> handover (4), park -> handover (3), park -> follow_up (1)

Missed Hot IDs: 14

- Case 1 (field mismatch: decision_maker). Exact extraction differs without changing the decision.
- Case 4 (field mismatch: budget, timeline). Exact extraction differs without changing the decision.
- Case 6 (field mismatch: timeline). Exact extraction differs without changing the decision.
- Case 7 (field mismatch: need). Exact extraction differs without changing the decision.
- Case 9 (field mismatch: timeline). Exact extraction differs without changing the decision.
- Case 11 (handover -> consultation, field mismatch: decision_maker). Even with gold facts the rubric yields Hot (70/100), consultation. Check labels and deterministic rules.
- Case 13 (field mismatch: decision_maker). Exact extraction differs without changing the decision.
- Case 14 (Hot -> Warm, consultation -> handover, field mismatch: need). Even with gold facts the rubric yields Warm (55/100), handover. Check labels and deterministic rules.
- Case 16 (field mismatch: need, timeline, decision_maker). Exact extraction differs without changing the decision.
- Case 17 (Warm -> Cold, follow_up -> handover, field mismatch: need, timeline). Gold facts restore the expected decision.
- Case 18 (follow_up -> handover, field mismatch: timeline, decision_maker). Even with gold facts the rubric yields Hot (65/100), consultation. Check labels and deterministic rules.
- Case 19 (field mismatch: need). Exact extraction differs without changing the decision.
- Case 20 (Warm -> Cold, follow_up -> handover, field mismatch: need). Gold facts restore the expected decision.
- Case 21 (field mismatch: need, budget). Exact extraction differs without changing the decision.
- Case 24 (field mismatch: need). Exact extraction differs without changing the decision.
- Case 25 (field mismatch: need). Exact extraction differs without changing the decision.
- Case 26 (field mismatch: need). Exact extraction differs without changing the decision.
- Case 27 (field mismatch: need). Exact extraction differs without changing the decision.
- Case 28 (follow_up -> handover). Even with gold facts the rubric yields Warm (50/100), handover. Check labels and deterministic rules.
- Case 29 (field mismatch: need, timeline). Exact extraction differs without changing the decision.
- Case 30 (field mismatch: need). Exact extraction differs without changing the decision.
- Case 31 (park -> handover, field mismatch: need). Gold facts restore the expected decision.
- Case 32 (park -> handover, field mismatch: need). Gold facts restore the expected decision.
- Case 33 (Cold -> Warm, park -> follow_up, field mismatch: need, timeline). Gold facts restore the expected decision.
- Case 35 (park -> handover, field mismatch: need). Gold facts restore the expected decision.
- Case 37 (field mismatch: need). Exact extraction differs without changing the decision.
- Case 38 (field mismatch: need, budget). Exact extraction differs without changing the decision.
- Case 39 (field mismatch: timeline). Exact extraction differs without changing the decision.
- Case 40 (field mismatch: timeline). Exact extraction differs without changing the decision.
