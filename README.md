# LeadPilot-AI

LeadPilot-AI aims to capture leads across channels, qualify and score them,
automate follow-ups, book consultations, and hand leads to a human when needed.
This scaffold contains only the project structure and dependency checks.

## Setup

With uv installed, run these commands from the repository root in PowerShell.

```powershell
uv venv --python 3.12
uv pip install -r requirements.txt
Copy-Item .env.example .env
uv pip check
.venv\Scripts\python.exe -m pytest -q
```

Skip the copy if you already have a local .env file. Import tests require no
credentials. Use GOOGLE_API_KEY for Gemini and keep LangSmith tracing disabled
unless you configure a LANGSMITH_API_KEY. Keep local data in data/.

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
and status. Missing, conflicting or shared contacts queue the event in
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

Only New and Qualifying leads are eligible. Nonblank message text goes to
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

See the [offline scoring rubric](docs/scoring.md) for weights, review flags and CRM usage.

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

## Offline LangGraph workflow

Use the graph as an explicit entry point for a single website or Instagram
submission. FastAPI remains capture-only. The graph can also resume a captured
submission when given the same channel, event ID and normalized data.

Run this example from the repository root with tracing disabled. It uses a
temporary database, a mocked structured Gemini response and no credentials.

```python
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock

from src.database import create_db_engine, init_db
from src.graph.workflow import build_graph
from src.models.qualification import Extraction

model = Mock()
facts = dict.fromkeys(Extraction.model_fields)
facts.update(need="CRM demo", budget="$500", timeline="today", decision_maker="I decide")
model.invoke.return_value = facts
with TemporaryDirectory() as folder:
    engine = create_db_engine(f"sqlite:///{Path(folder).as_posix()}/demo.db")
    try:
        workflow = build_graph(init_db(engine), model=model)
        print(workflow.invoke({
            "source": "website",
            "payload": {"event_id": "demo", "email": "alex@example.invalid",
                        "message": "CRM demo $500 today I decide"},
        }))
    finally:
        engine.dispose()
```

Conditional edges use CRM state to skip terminal leads, leave unlinked events
in review and resume scored leads at routing. Sensitive text recognized by
the contact policy bypasses inference. Review flags, including sparse Cold records, trigger the existing simulated handover. A newer linked Instagram
or website submission can continue a Hot conversation.

Each stage commits independently. Timeouts, connection failures and SQLAlchemy
operational errors get up to three attempts per stage. Malformed model output
uses the qualifier's existing repair budget. Persistent post-capture failures
are recorded in ErrorQueue when available. Replay the original submission to
resume and resolve workflow errors. Capture failures must be retried by the
caller. Conflicting IDs are rejected. The graph never sends real messages.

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

## Offline evaluation

Run `.venv\Scripts\python.exe -m evaluation.run` from the repository root.
The harness reads [50 labeled cases](evaluation/cases.json), uses isolated
temporary SQLite databases, disables tracing and replays identical scripted
outputs for qualification prompts v1 and v2. Production defaults to revised v2. Pass prompt_version="v1" for the earlier prompt.
See [simulated results](evaluation/reports/simulated.md) and
[per-case JSON](evaluation/reports/simulated.json). These results measure
the local workflow under fixed mock assumptions. They cannot establish LLM
accuracy or rank prompt quality. Token rates are hypothetical.

## Local Streamlit dashboard

Run from the repository root with the project environment installed.

```powershell
.venv\Scripts\python.exe -m streamlit run streamlit_app.py
```

Open http://127.0.0.1:8501. The default demo populates an empty
`data/dashboard-demo.db` with 15 synthetic leads using the CRM schema.
Changes persist across restarts. The evaluation view reads the committed
simulated report. No model, API server, credentials or messages are required.

To inspect an existing local CRM, append `-- --crm` to the command. This
uses DATABASE_URL and never seeds demo leads. Keep the app on a trusted
local machine. It has no sign-in and displays CRM names and extracted text.

Filter the pipeline by name or ID, score, status and channel. Open Lead details
or Human review, select a lead and choose a reason. Check the lead ID before
confirming. Handover changes eligible Scored or Follow-up Sent records to
Handed Over and records the reason in history. It does not notify anyone,
assign an owner or resolve open errors. Unlinked issues stay visible in
Human review even when lead filters are active.

## Metadata-only LangSmith traces

Leave LANGSMITH_TRACING and LANGCHAIN_TRACING_V2 disabled to prevent
automatic recording of graph state and model messages. Set LEADPILOT_TRACING
to true in the local .env and configure LANGSMITH_API_KEY, LANGSMITH_PROJECT
and the official LANGSMITH_ENDPOINT for the workspace (US, EU or AWS US).
Set LANGSMITH_WORKSPACE_ID if needed. Use this entry point with the compiled
workflow and submission from the offline example.

```python
from src.graph.tracing import invoke_workflow

result = invoke_workflow(workflow, submission)
```

The wrapper disables automatic tracing during invocation. After completion it
exports one root and child runs with generated IDs, node names, timing and
fixed outcomes. It excludes CRM IDs, payloads, model responses and exception
text. Failed exports are audited locally without retrying CRM actions.
Use offline=True to skip trace configuration and export entirely. For fully
offline execution also supply a mock model. Direct graph.invoke calls and
offline evaluation do not opt into this exporter.

## Live Gemini evaluation

The original [live Markdown](evaluation/reports/live.md) and [live JSON](evaluation/reports/live.json)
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

The [live regression report](evaluation/reports/regression.md) compares the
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
