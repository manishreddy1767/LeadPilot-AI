# Evaluation · From prompt comparison to routing safety

**Revised v2 found all 15 Hot leads and matched 46 of 50 expected actions.** All 10 Cold leads avoided outreach. Four actions still disagreed with their labels. Two of those disagreements persist even when the scorer receives the expected facts.

## What was measured

The [same 50 synthetic submissions](../evaluation/cases.json) ran through LangGraph with `gemini-3.5-flash-lite`. The original paired run used v1 and original v2. A later run evaluated revised v2 with changes to the prompt, evidence handling, scoring and routing. The cases informed those changes. This comparison measures the combined workflow on a development set and cannot isolate the effect of prompt wording or predict production performance.

| Measure | Original v1 | Original v2 | Revised v2 |
| --- | ---: | ---: | ---: |
| Correct classifications | 34/40 (85%) | 36/40 (90%) | 37/40 (92.5%) |
| Hot recall | 12/15 (80%) | 14/15 (93.33%) | 15/15 (100%) |
| Hot precision | 92.31% | 100% | 93.75% |
| Exact extraction, 320 slots | 90.94% | 88.44% | 98.44% |
| Exact extraction, 115 populated slots | 75.65% | 70.44% | 95.65% |
| Correct actions, all cases | 38/50 (76%) | 40/50 (80%) | 46/50 (92%) |
| Correct actions, intent cases | 28/40 (70%) | 30/40 (75%) | 36/40 (90%) |
| Mean / p95 workflow time | 2.19 / 5.11 s | 1.82 / 3.97 s | 2.08 / 4.11 s |
| Reported input + output tokens | 6,387 + 2,822 | 3,787 + 2,802 | 5,507 + 2,719 |
| Total tokens | 9,209 | 6,589 | 8,226 |

IDs 1–40 have intent labels. IDs 41–50 cover adversarial or sensitive content, opt-outs and missing contact information. These ten cases have action labels only and bypass inference. Extraction compares eight persisted fields per intent case, excluding the email supplied at intake. Matching empty values count toward overall accuracy. The populated measure focuses on explicit facts.

Each run had 40 successful responses. The runs recorded three, one and three HTTP 503 responses respectively, and no HTTP 429s. Latencies exclude deliberate pacing. The recorded estimate was **$0 per run** on the confirmed free tier. No invoice was checked.

## Confusion matrices

Each cell lists predictions in **Hot / Warm / Cold** order. No intent case was unscored.

| Expected class | Original v1 | Original v2 | Revised v2 |
| --- | ---: | ---: | ---: |
| Hot · 15 | 12 / 3 / 0 | 14 / 1 / 0 | 15 / 0 / 0 |
| Warm · 15 | 1 / 12 / 2 | 0 / 13 / 2 | 1 / 12 / 2 |
| Cold · 10 | 0 / 0 / 10 | 0 / 1 / 9 | 0 / 0 / 10 |

Original v2 gained two Hot detections over v1 but sent case 33, “Only browsing”, toward a Warm follow-up. Revised v2 parked it. The French timing case 14 and Spanish duration case 28 also returned to their expected actions. The revised workflow spent 1,637 more tokens than original v2. Hot precision fell because one Warm lead crossed the Hot threshold.

## Four remaining routing discrepancies

The [regression analysis](../evaluation/regression.py) checks the deterministic rubric with the labeled facts and a valid email. This helps separate extraction mismatches from policy disagreements.

| Case and request | Expected | Observed | Diagnosis |
| --- | --- | --- | --- |
| 11 · Owner requests lead tracking for $200, no timeline | Hot · handover | Hot · consultation | Need 30, budget 20, authority 15 and contact 5 give 70 points and 0.8 coverage. The rubric allows the invitation despite missing timing. |
| 17 · Trial in one year, CEO signs | Warm · follow-up | Cold · handover | The need differed from the label. Low confidence triggered review. With “trial” and the other labeled facts, the scorer gives 55 points and permits follow-up. |
| 18 · Director needs training within 90 days | Warm · follow-up | Hot · consultation | Need 30, timeline 15, authority 15 and contact 5 give exactly 65. The inclusive Hot threshold conflicts with the label. |
| 20 · Quote for $250 in four months | Warm · follow-up | Cold · handover | The need differed from the label. With “quote” and the other labeled facts, the scorer gives 60 points and permits follow-up. |

Five exact fields differed in the revised run. Cases 7, 9 and 33 retained the correct action despite a field mismatch. The reports retain field names and outcomes, so the exact raw model replies cannot be reconstructed from them.

**Recommended next checks.** Review the timing policy and threshold labels for cases 11 and 18. Test short trial and quote requests like cases 17 and 20 on fresh examples before changing extraction again.

## Evidence

- Original paired run at `74b90d0` — [report](../evaluation/reports/live.md) and [per-case results](../evaluation/reports/live.json)
- Revised v2 at `898ccb9` — [release checks](../evaluation/reports/regression.md) and [per-case results](../evaluation/reports/regression.json)
- [Offline benchmark](../evaluation/reports/simulated.md) — identical scripted responses, useful for workflow checks only
- [Prompt versions](../prompts/README.md) and [scoring rules](scoring.md)
