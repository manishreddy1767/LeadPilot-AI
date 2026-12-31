# Local operations

Start with the [offline setup and walkthrough](../README.md). To configure local services, copy [.env.example](../.env.example) to `.env` only if it does not exist. Keep credentials out of version control.

## SQLite CRM

Run `.venv\Scripts\python.exe -m src.database` from the repository root to
create missing tables at DATABASE_URL (default `sqlite:///data/leadpilot.db`).
Use Python 3.12 or later for SQLite transaction control. Tests use temporary
databases and synthetic records.

```python
from src.database import create_db_engine, init_db
from src.models.crm import Lead, LeadStatus

engine = create_db_engine()
sessions = init_db(engine)
with sessions.begin() as db:
    lead = Lead(source="demo", email="demo@example.invalid")
    db.add(lead)
    db.flush()
    lead.status = LeadStatus.QUALIFYING
```

The context commits on success and rolls back on exceptions. Use ORM objects
through this session factory. Bulk updates and raw SQL bypass Python transition
checks and history. Flush each intermediate status before setting the next.

Leads progress from New to Qualifying to Scored, then to Follow-up Sent or
directly to Handed Over. Follow-up Sent can advance to Handed Over. Any active
status can move to Closed or Opted-out. Both are terminal.

Creation and updates generate activity entries. Append LeadActivity records for
other interactions. Deleting a lead deletes its history and follow-ups and
detaches retained webhook and error records. Use Closed to preserve history.

Use naive UTC timestamps, confidence from 0 to 1, and a flat qualification
dictionary. Email lookup ignores ASCII case. Store phones in a consistent
format for exact lookup. Contacts may be shared. Insert WebhookEvent and
related writes in one transaction so a repeated source and idempotency key
roll back together.

## Local webhook intake
Run `.venv\Scripts\python.exe -m uvicorn src.main:app` from the repository
root. Startup initializes the CRM. Use a trusted relay for sender authentication
and Meta subscription verification. These routes do not verify signatures or
implement the Meta challenge. Keep them private.

Send JSON to `POST /webhooks/website` or `POST /webhooks/instagram`.
Try the synthetic fixtures in PowerShell with the server running.

```powershell
foreach ($channel in 'instagram', 'website') {
    Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/webhooks/$channel" -ContentType application/json -InFile "tests/fixtures/$channel.json"
}
```

Use a stable event_id per channel. Optional fields are name, email, phone
(including country code), message and, for Instagram, sender_id. Email is
lowercased and phone punctuation removed. Instagram also accepts Instagram
messaging batches with entry[].messaging[].sender.id and message.mid.
Only a standalone email or international +phone in message.text is used as
a contact. Echoes and non-message deliveries are skipped. Sender IDs and
names alone never merge leads.

HTTP 200 returns created, matched, duplicate or review (a results array for
batches). Matching fills only blank fields and preserves the original channel
unless an opt-out changes status. Missing, conflicting or shared contacts queue the event in
ErrorQueue for manual review. Normalized payloads, including messages and
contacts, are stored in WebhookEvent. Protect the database accordingly.

Changed data under the same channel and event ID returns 409. Invalid input
returns 422. Database errors return 503 and roll back the whole request.
Retry with the original IDs and payload.

## Gemini qualification
Set GOOGLE_API_KEY and GEMINI_MODEL in .env to a key and a Gemini model
supporting JSON schema output. Qualification runs explicitly. Webhook intake
does not invoke Gemini. Use the local WebhookEvent.id of a linked event.

```python
from src.agents.qualification import qualify_event
from src.database import create_db_engine, init_db

sessions = init_db(create_db_engine())
result = qualify_event(sessions, event_id=1)  # replace with your CRM row ID
```

Only New and Qualifying leads are eligible. Eligible nonblank message text goes to
Gemini and can contain personal data. Keep tracing disabled unless approved.
The qualification prompts separate untrusted text from instructions. The agent validates
the schema, retries malformed responses twice and discards values absent
from the message before normalizing contacts. Exact quotes can still be
misinterpreted. Treat extracted facts as unverified.

Lead.qualification retains existing facts and omits unknown fields. Existing
CRM contacts take precedence. Suggested contacts never change matching keys.
Each successful event records a qualification activity and moves a New lead to
Qualifying. The result contains facts and up to two questions across the
lead's lifetime, recorded for review without sending them. Replaying an event
returns current facts without new questions. A failed extraction leaves the
CRM unchanged.

See the [offline scoring rubric](scoring.md) for weights, review flags and CRM usage.

## Graph recovery

A graph invocation commits each stage independently. Timeouts, connection failures and SQLAlchemy operational errors get up to three attempts per guarded stage. The caller must retry failed capture. After capture, persistent errors enter ErrorQueue when available. Replay the same submission to resume. A successful finish resolves workflow errors for that event.

## Simulated routing
Call `src.services.routing.route_lead(sessions, lead_id)` after scoring.
The service stores each decision in a routing activity. A message is a local
simulation and advances the CRM to Follow-up Sent. It creates no delivery
job, external request or reservation. Sent FollowUp rows and simulated
messages share a lifetime limit of three per lead.

- Opted-out, Closed and Handed Over leads are blocked. Recognized
  opt-outs on linked submissions update status during ingestion.
- Sensitive cases, confidence below 0.8 or absent, and scoring review flags
  take priority and advance to Handed Over without a message. Use
  `sensitive_case=True` for known concerns. Text checks are multilingual keyword
  heuristics and can miss requests or flag unrelated text.
- Hot starts with a consultation invitation. For a newer linked inbound
  message pass `reply_event_id` using the latest local WebhookEvent.id.
  Explicit assent such as "yes" or "send the link" returns [MEETING_LINK].
  Other replies park the conversation. No slots or bookings are promised.
- Warm gets one personalized follow-up. Cold parks without a message and
  stays Scored. The v2 scorer permits parking with explicit low intent,
  enough evidence and no review flags. Sparse Cold records go to handover.

The initial decision and each reply ID are processed once per lead. SQLite
serializes routing writes. Retrying cannot append another simulated message.

## Audit and intake controls
The leadpilot.audit logger emits JSON lines to stderr. Capture stderr in the
deployment log sink for retention. Correlate by internal webhook and lead IDs.
Input and model output records list fields present. Contact values, free text,
external IDs, prompts and raw exceptions are omitted. The model version is
the configured Gemini identifier or "injected" for an unversioned test double.
CRM decisions and simulated actions are emitted after commit. Audit logs are
operational telemetry and do not replace transactional CRM history. Raw CRM
data still requires restricted access. Keep external tracing disabled.

The FastAPI app allows 60 webhook POST requests per rolling minute across
both channels per worker. Override with create_app(limit_per_minute=...).
HTTP 429 includes Retry-After. Instagram requests over 50 deliveries return
413. Limits reset on restart and do not coordinate across workers. Keep the
trusted relay and enforce authentication and body size limits there.

Text checks normalize Unicode and use selected phrases in English, Hindi,
Spanish, French, German, Portuguese, Arabic and Chinese. They are heuristic.
Recognized prompt injection and sensitive text skip inference and trigger
review. Opt-out takes priority on linked leads. Unlinked submissions require
manual review. No detector guarantees coverage of every language or wording.

## Metadata-only LangSmith traces
Leave LANGSMITH_TRACING and LANGCHAIN_TRACING_V2 disabled to prevent
automatic recording of graph state and model messages. Set LEADPILOT_TRACING
to true in the local .env and configure LANGSMITH_API_KEY, LANGSMITH_PROJECT
and the official LANGSMITH_ENDPOINT for the workspace (US, EU or AWS US).
Set LANGSMITH_WORKSPACE_ID if needed. Use this entry point with the compiled
workflow and submission from the [README example](../README.md). Replace the invocation inside the temporary database context before the engine is disposed.

```python
from src.graph.tracing import invoke_workflow

result = invoke_workflow(graph, event)
```

The wrapper disables automatic tracing during invocation. After completion it
exports one root and child runs with generated IDs, node names, timing and
fixed outcomes. It excludes CRM IDs, payloads, model responses and exception
text. Failed exports are audited locally without retrying CRM actions.
Use offline=True to skip trace configuration and export entirely. For fully
offline execution also supply a mock model. Direct graph.invoke calls and
offline evaluation do not opt into this exporter.

## Reproduce the offline evaluation

Run `.venv\Scripts\python.exe -m evaluation.run` on the [synthetic cases](../evaluation/cases.json). This rewrites the simulated reports, including local latency measurements. Use a separate checkout to preserve the submitted snapshots. The same scripted responses go to both variants.

## Live Gemini evaluation

**To preserve the original reports, run the following in a separate checkout.** The paired renderer writes to the original report paths. Use commit `74b90d0` for the original pair. A new paired run on the current branch uses revised v2. Keep the original live JSON as the baseline for the regression command.
The original [live Markdown](../evaluation/reports/live.md) and [live JSON](../evaluation/reports/live.json)
are separate from the scripted baseline. The responses are from Gemini on
synthetic data. The results describe this workflow and these labels only.

Check the project tied to GOOGLE_API_KEY in Google AI Studio before each run.
Use only a confirmed free-tier project with paid billing disabled. The CLI flag
is an operator attestation. The model metadata API cannot verify billing.
The runner checks GEMINI_MODEL against gemini-3.5-flash-lite, uses the existing
key locally, and never configures billing. Run one process at a time with no
other traffic on this quota. No LangSmith export is performed.

```powershell
.venv\Scripts\python.exe -m evaluation.live --confirmed-free-tier
.venv\Scripts\python.exe -m evaluation.live_report
```

The first command begins or resumes the campaign. The second renders the
latest checkpoint without network access. The 50 independent cases run
through LangGraph once per prompt. Safety and missing-contact cases run
first and should bypass generation. The remaining cases rotate by intent,
alternating which prompt goes first. Only the synthetic message and extraction
instructions/schema go to Gemini. Gold labels and scripted outputs stay local.

Requests are sequential with at least 12.1 seconds between starts, including
repairs and retries. Each prompt/case has a three-request ceiling per run.
The first HTTP 429 stops the entire run without automatic resumption. Other
nontransient HTTP errors also stop it. After quota is available, rerun the
first command to skip completed pairs of prompt and case ID. A rejected case
remains incomplete. The ignored evaluation/results/gemini-live.json checkpoint
records timings, provider token counts, status and evaluated outcomes without
raw replies, keys or contact values. Its model and fixture fingerprint must
match to resume. Temporary CRM files are discarded at process exit.

### Candidate regression

The [live regression report](../evaluation/reports/regression.md) compares the
revised v2 workflow with the saved v2 baseline. The new prompt requests
concise, verbatim service descriptions. A shared extraction step preserves
source-language timing, rejects uncertain timing and keeps explicit negative
evidence. Before drafting, the router checks for low intent independently
of the score. Contradictions go to review. The synthetic cases informed
these changes, so the comparison is for regression testing.

To regenerate only the candidate, first follow the free-tier checks above.
The second command works from the local candidate checkpoint without a key.

```powershell
.venv\Scripts\python.exe -m evaluation.live --confirmed-free-tier --v2-regression
.venv\Scripts\python.exe -m evaluation.regression
```

This uses a separate ignored checkpoint and leaves the historical paired
reports untouched. A new paired run with changed prompts requires archiving
the original checkpoint and baseline reports first.
