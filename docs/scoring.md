# Lead scoring rubric · v2

**Score buying intent out of 100. Assess whether to act separately.** The [scorer](../src/services/scoring.py) uses saved qualification facts and prefers CRM contact details. Missing and unrecognized evidence earns zero. The denominator stays at 100.

| Signal | Maximum | Rule |
| --- | ---: | --- |
| Need | 30 | A stated need with at least three consecutive letters after filtering uncertain, negative and generic responses. |
| Budget | 20 | A recognized positive amount or funding statement such as “approved”. No currency conversion or minimum spend. |
| Timeline | 25 | Urgent or near-term phrases and durations up to 30 days earn 25. Allow 15 for 31–90 days and 5 beyond 90 days. |
| Decision-maker | 15 | A recognized approval phrase, role or self-confirmation. A person's name alone is insufficient. |
| Contact | 10 | Five each for a valid email and phone format. This does not prove ownership. |

For ranges, use the upper bound. Weeks count as 7 days, months as 30 and years as 365. [Timing rules](../src/services/evidence.py) recognize selected phrases including “demain”, “mañana” and “6 meses”. The CRM keeps source wording.

## Decision order

1. An explicit negative need such as “only browsing” overrides the total and yields **Cold**.
2. **Hot** requires at least 65 points and a stated need.
3. **Warm** requires at least 35 points if neither prior rule applies. The remainder is **Cold**.

## When to review

Confidence is the number of signals with recognized positive or explicit negative evidence divided by five. Negative evidence can increase coverage without adding points.

Review is required below 0.8 confidence, without a valid contact, or without a stated need. A clear negative need permits parking if coverage is at least 0.8, contact is valid and the only points come from contact. Contradictory buying evidence requires review. [Routing](../src/services/routing.py) independently checks opt-outs, sensitivity and conflicting low intent.

**Worked examples**

- A stated need, urgent timing and both contact methods earn 30 + 25 + 10 = **65**. Three known signals give 0.6 confidence. The lead is Hot and goes to a human.
- “Just browsing”, “no budget”, “no timeline” and a valid email earn **5**. Four known signals give 0.8 confidence. The lead is Cold and parks without outreach.

Scoring moves a Qualifying lead to Scored. The CRM stores the label, reason and confidence on the lead and the point breakdown and review flag in its scoring activity.
