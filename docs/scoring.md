# Lead scoring rubric v2

The engine adds up to 100 points without a model, credentials, network access
or a clock. These are initial policy choices. The [live evaluation](../evaluation/reports/live.md)
uses synthetic examples and does not measure production recall.

| Signal | Points | Evidence counted |
| --- | ---: | --- |
| Need | 30 | A stated need containing at least three consecutive letters after filtering placeholders and common negatives. |
| Budget | 20 | Positive numeric amount, optionally with a supported currency or k/m suffix, or explicit funding such as "budget approved". No minimum spend or currency conversion. |
| Timeline | 25 / 15 / 5 | Urgent terms, this or next week/month, or up to 30 days earn 25. Days 31 through 90 earn 15. Longer durations earn 5. Use the upper end of a stated range, 7 days per week, 30 per month and 365 per year. |
| Decision-maker | 15 | Explicit self-confirmation, an approval phrase or a recognized role such as owner or director. A name alone earns zero. |
| Contact quality | 10 | Five each for email and phone passing webhook format checks. CRM fields take precedence over extracted suggestions. Format does not establish ownership or deliverability. |

Missing, unrecognized and uncertain evidence earns zero. The denominator
always stays at 100. Timing rules also recognize selected non-English expressions
such as French "demain", Spanish "mañana" and "6 meses". The CRM retains the
original quote. Scoring converts durations to the same day bands without
inventing calendar dates. Ambiguous timing is withheld when uncertainty or
multiple candidate time expressions are detected. Coverage is heuristic.
Company and location carry no points.

## Labels and review

- Hot requires 65 or more and a stated need. A CRM request (30), urgent
  timing (25) and both contact methods (10) suffice without a budget or
  approval role. This favors recall.
- Warm starts at 35 and includes totals above 64 without a stated need.
- Cold is below 35 or has an explicit negative need. A negative need overrides
  buying signals and contradictory evidence requires review. Before any
  consultation or follow-up, routing checks linked messages and saved need
  for low intent, including "only browsing". A conflicting non-Cold score
  results in handover without outreach.

Confidence is the fraction of the five signals with recognized positive or
explicit negative evidence. An explicit negative contributes zero points.
Examples include "just browsing", "no budget", "no timeline" and "not the
decision maker". Uncertain or missing values do not count. Confidence measures
coverage, not conversion probability. Flag human review below 0.8, when need
is absent, or when neither contact passes validation. One exception allows
Cold parking when a negative need is explicit, all buying signals earn zero,
a valid contact exists and coverage is at least 0.8. For example, "just
browsing", "no budget", "no timeline" and a valid email qualify. Sparse Cold
records still require review. Review is independent
of label. The 65-point example has 0.6 confidence and requires review.

## Usage and storage

Call `src.services.scoring.evaluate(facts)` for a pure preview. To persist,
call `score_lead(sessions, lead_id)` from the same module with the session
factory returned by `init_db`. Only Qualifying leads can transition to Scored.
Repeated attempts on Scored leads are rejected. No owner or route is assigned.

The transaction writes the label, reason and confidence to Lead and the full
report to LeadActivity with kind `scoring`. Its details include rubric version,
points, needs_review and each signal's points and evidence category. Raw
contact values and message quotes are excluded. Failure rolls back both writes.
