# Qualification prompt pack

The [qualification agent](../src/agents/qualification.py) sends a system prompt and a separate human message containing a JSON object with one `message` string. The text is untrusted. Scoring, routing and question selection happen in Python.

| Artifact | Role |
| --- | --- |
| [v1](qualification.v1.txt) | Baseline with explicit authority, uncertainty and instruction-handling rules |
| [Original v2](archive/qualification.v2.txt) | Historical baseline copied from commit `74b90d0`. The archive is outside the runtime prompt selection. |
| [Revised v2](qualification.v2.txt) | Default since `898ccb9`. Requests concise service phrases, separate amounts, timing and roles, and preservation of negatives. |
| [Repair v1](qualification-repair.v1.txt) | Shared suffix for both selectable versions after a validation or parsing failure |
| [Extraction JSON schema](extraction.schema.json) | Export of [Extraction.model_json_schema()](../src/models/qualification.py) |

Both v2 runs use the identifier `v2`. Use the commit and the [evaluation record](../docs/evaluation.md) to distinguish them. The historical v2 text cannot be selected by passing `v2` in the current checkout.

## Contract

Every response must contain all nine keys. Additional properties are forbidden. A value is either JSON `null` or a strict string of 1–500 characters after trimming. Numbers, booleans and empty strings fail validation. Unknown facts stay null. Preserve currency, timing and authority as quotes.

**Example input**

```json
{"message":"I decide. CRM demo today, $500."}
```

**Example conforming output**

```json
{
  "need": "CRM demo",
  "budget": "$500",
  "timeline": "today",
  "decision_maker": "I decide",
  "company": null,
  "location": null,
  "name": null,
  "email": null,
  "phone": null
}
```

## From model output to CRM

1. The [contact policy](../src/services/contact_policy.py) screens for opt-outs, sensitive content and injection attempts. Recognized sensitive messages skip inference. Empty messages require no model call.
2. The extractor allows three attempts. After the first malformed response it appends the repair text and retries from the original input. It never adds the malformed reply to the prompt.
3. Pydantic checks shape. Grounding then rejects unsupported quotes and placeholder values. [Evidence rules](../src/services/evidence.py) can shorten quoted needs, recover explicit timing or negatives from the source, and withhold ambiguous timing. Contact fields use the [submission validators](../src/models/webhooks.py).
4. The CRM omits unknowns, keeps existing facts and gives stored contacts precedence. Extracted contacts do not change matching keys. Up to two clarification questions per lead are saved for review.

Schema compliance cannot establish intent or verify ownership of a phone number. For example, “Only browsing” must not be turned into a request for a follow-up.
