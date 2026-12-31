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
