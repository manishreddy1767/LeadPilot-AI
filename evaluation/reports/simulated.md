# Simulated LeadPilot workflow evaluation

Simulated workflow results only. No live LLM accuracy or prompt quality is measured.

| Prompt | Hot recall | Extraction | Populated | Routing | Identity | Mean / P95 ms | Calls | Est. USD |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| v1 | 86.67% | 98.44% | 96.52% | 86.00% | 100.00% | 27.67 / 39.489 | 41 | 0.00353975 |
| v2 | 86.67% | 98.44% | 96.52% | 86.00% | 100.00% | 28.814 / 35.643 | 41 | 0.00280175 |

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
| Hot | 13 | 2 | 0 | 0 | 92.86% | 86.67% |
| Warm | 1 | 14 | 0 | 0 | 87.50% | 93.33% |
| Cold | 0 | 0 | 10 | 0 | 100.00% | 100.00% |

Estimated tokens 7435 input and 1681 output.

### Failure analysis

- Case 6 (field mismatch: timeline). Script omitted a labeled field.
- Case 11 (handover -> consultation). Three buying signals plus contact reach 80% coverage despite missing timing. The label expects review.
- Case 12 (Hot -> Warm, consultation -> handover, field mismatch: budget). Script omitted a labeled field.
- Case 14 (Hot -> Warm, consultation -> handover). French timing 'demain' is not recognized by the English timeline rules.
- Case 18 (Warm -> Hot, follow_up -> consultation). 90 days earns 15 points. Total hits the inclusive 65-point Hot threshold despite the Warm label.
- Case 19 (follow_up -> handover, field mismatch: timeline). Script omitted a labeled field.
- Case 28 (follow_up -> handover). Spanish duration '6 meses' is not recognized, reducing confidence below 80%.
- Case 32 (park -> handover, field mismatch: budget). Script omitted a labeled field.
- Case 40 (field mismatch: timeline). Script supplied a disputed timeline that passed quote matching.

## v2 actual rows and predicted columns

| Actual | Hot | Warm | Cold | Unscored | Precision | Recall |
|---|---:|---:|---:|---:|---:|---:|
| Hot | 13 | 2 | 0 | 0 | 92.86% | 86.67% |
| Warm | 1 | 14 | 0 | 0 | 87.50% | 93.33% |
| Cold | 0 | 0 | 10 | 0 | 100.00% | 100.00% |

Estimated tokens 4483 input and 1681 output.

### Failure analysis

- Case 6 (field mismatch: timeline). Script omitted a labeled field.
- Case 11 (handover -> consultation). Three buying signals plus contact reach 80% coverage despite missing timing. The label expects review.
- Case 12 (Hot -> Warm, consultation -> handover, field mismatch: budget). Script omitted a labeled field.
- Case 14 (Hot -> Warm, consultation -> handover). French timing 'demain' is not recognized by the English timeline rules.
- Case 18 (Warm -> Hot, follow_up -> consultation). 90 days earns 15 points. Total hits the inclusive 65-point Hot threshold despite the Warm label.
- Case 19 (follow_up -> handover, field mismatch: timeline). Script omitted a labeled field.
- Case 28 (follow_up -> handover). Spanish duration '6 meses' is not recognized, reducing confidence below 80%.
- Case 32 (park -> handover, field mismatch: budget). Script omitted a labeled field.
- Case 40 (field mismatch: timeline). Script supplied a disputed timeline that passed quote matching.
