# Simulated LeadPilot workflow evaluation

Simulated workflow results only. No live LLM accuracy or prompt quality is measured.

| Prompt | Hot recall | Extraction | Populated | Routing | Identity | Mean / P95 ms | Calls | Est. USD |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| v1 | 93.33% | 99.38% | 98.26% | 94.00% | 100.00% | 22.913 / 25.23 | 41 | 0.00353975 |
| v2 | 93.33% | 99.38% | 98.26% | 94.00% | 100.00% | 23.725 / 27.488 | 41 | 0.00335750 |

The scripts are fixed across variants. Only the input token estimate responds to prompt wording. Local timing varies between runs.

## Method

- Each prompt uses a fresh SQLite database and the same ordered 50 synthetic submissions. The scripted model returns mostly gold-derived quotes with fixed omissions, an unsupported value, an ambiguous quote and one malformed first response. Both prompts share the v1 repair text.
- Classification uses 40 intent labels. Seven policy handovers, two opt-outs and one missing-contact review are action-only labels. Routing uses all 50. Case 50 creates no lead.
- Extraction compares eight persisted fields per intent case by exact match, counting nulls. Structured email is excluded. Populated accuracy counts only nonempty gold fields.
- Identity checks use six replays, two cross-channel contacts and one conflicting email/phone pair after the main run. Timing and cost exclude these probes.
- Latency measures local graph invocation including SQLite and mocks. P95 uses nearest rank. Tokens approximate one per four characters of prompt, JSON envelope and reply, rounded up per call. Hypothetical rates are $0.25/M input and $1/M output, excluding schema and provider overhead. Actual provider spend is $0.

## v1 actual rows and predicted columns

| Actual | Hot | Warm | Cold | Unscored | Precision | Recall |
|---|---:|---:|---:|---:|---:|---:|
| Hot | 14 | 1 | 0 | 0 | 93.33% | 93.33% |
| Warm | 1 | 14 | 0 | 0 | 93.33% | 93.33% |
| Cold | 0 | 0 | 10 | 0 | 100.00% | 100.00% |

Estimated tokens 7435 input and 1681 output.

### Failure analysis

- Case 11 (handover -> consultation). Three buying signals plus contact reach 80% coverage despite missing timing. The label expects review.
- Case 12 (Hot -> Warm, consultation -> handover, field mismatch: budget). A model field was omitted or rejected.
- Case 18 (Warm -> Hot, follow_up -> consultation). 90 days earns 15 points. Total hits the inclusive 65-point Hot threshold despite the Warm label.
- Case 33 (field mismatch: need). The retained low-intent quote includes 'Only' while the label uses 'browsing'.

## v2 actual rows and predicted columns

| Actual | Hot | Warm | Cold | Unscored | Precision | Recall |
|---|---:|---:|---:|---:|---:|---:|
| Hot | 14 | 1 | 0 | 0 | 93.33% | 93.33% |
| Warm | 1 | 14 | 0 | 0 | 93.33% | 93.33% |
| Cold | 0 | 0 | 10 | 0 | 100.00% | 100.00% |

Estimated tokens 6706 input and 1681 output.

### Failure analysis

- Case 11 (handover -> consultation). Three buying signals plus contact reach 80% coverage despite missing timing. The label expects review.
- Case 12 (Hot -> Warm, consultation -> handover, field mismatch: budget). A model field was omitted or rejected.
- Case 18 (Warm -> Hot, follow_up -> consultation). 90 days earns 15 points. Total hits the inclusive 65-point Hot threshold despite the Warm label.
- Case 33 (field mismatch: need). The retained low-intent quote includes 'Only' while the label uses 'browsing'.
