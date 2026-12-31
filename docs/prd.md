# Mini PRD · LeadPilot-AI

## Problem and intended outcome

A website inquiry and an Instagram message can represent the same person. One message may contain a clear request and deadline while the other supplies only a contact. An operator needs to see what is known, why a lead was prioritized and whether another response is appropriate.

LeadPilot-AI is a local prototype for reviewing these decisions before any real outreach. Its primary user is the person triaging inbound leads. A reviewer can also inspect policy decisions and compare model runs against labeled examples.

## User journey

1. A submission arrives with a source and event ID. The system normalizes contacts, links a unique match or records a new lead. Missing or ambiguous contacts remain available for review.
2. The operator runs the workflow. It extracts supported facts, records missing information and assigns a score with evidence. The operator can inspect the reason even when the recommended action is handover.
3. For an eligible Hot lead, the system drafts an invitation. A newer linked reply explicitly requesting a link can produce a placeholder. Warm leads can receive a simulated follow-up. Cold leads park or go to review.
4. The operator inspects a lead in Streamlit, chooses a reason and confirms manual handover. The CRM stores the action and prevents another automated draft for that lead.

## Requirements and acceptance checks

| Requirement | Observable acceptance check |
| --- | --- |
| Preserve identity across channels | Replaying an unchanged event creates no extra lead or draft. A reused key with changed content is rejected. Ambiguous contacts never merge automatically. |
| Qualify conservatively | The [schema](../prompts/extraction.schema.json) requires nine nullable keys. Unsupported quotes are discarded. At most two questions are recorded per lead. |
| Explain decisions | The [rubric](scoring.md) produces a class, evidence, points, confidence and review flag. Low confidence can override a Hot route. |
| Respect contact preferences | Recognized linked opt-outs suppress messaging. Sensitive or injection-like input bypasses inference. Sent follow-ups and simulated drafts share a three-message cap. |
| Support intervention | Only Scored and Follow-up Sent leads qualify for manual handover. Reject a stale version, missing confirmation or invalid reason. |
| Recover safely | A failed transaction rolls back. A repeated workflow submission can resume from committed CRM state. |
| Keep the demo reproducible | Offline tests use synthetic data. The dashboard uses a separate demo database and can show the scripted benchmark without credentials. |

## Release decision

The [regression checks](../evaluation/regression.py) require a complete run, no Cold outreach, correct policy actions without inference, preserved Hot recall and routing accuracy, and improved accuracy on populated fields. Revised v2 passed on the development set. [Four routing mismatches](evaluation.md) remain. The results do not establish performance on unseen leads.

## Boundaries and risks

The prototype does not send messages, reserve appointments, assign a salesperson on handover or authenticate webhook senders. FastAPI saves submissions and the graph runs explicitly. Streamlit has no sign-in. Contact matching, sensitivity detection and multilingual timing depend on rules that can miss context. Keep the system local and protect the SQLite files.

Before considering unattended use, resolve the disputed routing labels, evaluate on fresh examples and address sender verification and dashboard access control. These are proposed next steps.
