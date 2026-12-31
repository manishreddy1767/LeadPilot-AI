# LeadPilot-AI

[Submission demo guide and transcript](demo/README.md) · 3 min 44 sec

LeadPilot-AI takes a website inquiry or Instagram message from intake to a proposed next step. It stores the lead in SQLite, extracts what the person said, scores the evidence and shows the decision in Streamlit. A reviewer can inspect the history and take over.

**All outreach is simulated.** A consultation invitation can lead to a `[MEETING_LINK]` placeholder. The application sends no messages, checks no calendar and makes no reservations.

On the [50-case synthetic regression](docs/evaluation.md), the revised workflow identified **15 of 15 Hot leads**, matched **46 of 50 expected actions** and drafted **no outreach for the 10 Cold leads**. The same cases informed development.

## Submission guide

| Document | What to look for |
| --- | --- |
| [Mini PRD](docs/prd.md) | Users, scope, acceptance checks and limitations |
| [Versioned prompt pack](prompts/README.md) | Original and revised prompts, repair policy, JSON schema and example |
| [Scoring rubric](docs/scoring.md) | 100-point calculation, confidence and review overrides |
| [Evaluation](docs/evaluation.md) | Three live results, failure analysis and four unresolved routes |
| [Reflection](docs/reflection.md) | What the failures taught us and what to test next |
| [AI coding-assistance disclosure](docs/ai-assistance.md) | Development assistance and runtime model use |
| [Operations guide](docs/operations.md) | Webhooks, CRM, tracing, retries and evaluation commands |

## Quick start

Use Python 3.12 and `uv`. From the repository root in PowerShell, run the following commands. The tests and dashboard demo need no credentials.

```powershell
uv venv --python 3.12
uv pip install -r requirements.txt
uv pip check
.venv\Scripts\python.exe -m pytest -q
.venv\Scripts\python.exe -m streamlit run streamlit_app.py
```

### Dashboard walkthrough

Open [the local dashboard](http://127.0.0.1:8501). On first use, an empty `data/dashboard-demo.db` receives 15 synthetic leads. Changes persist. The demo stays separate from the configured CRM.

1. **Pipeline** — Filter by Hot, inspect the score and status counts, then clear the filter.
2. **Lead details** — Find Mira in a fresh demo. Inspect the evidence, confidence and activity history.
3. **Manual handover** — Choose a reason, check the displayed lead ID and confirm. Verify the new activity and the Handed Over status in **Human review**. If Mira was already handed over, use another Scored or Follow-up Sent lead.
4. **Follow-ups** — Compare scheduled records with simulated drafts. No delivery service runs.
5. **Evaluation** — Inspect the scripted benchmark. The [live comparison](docs/evaluation.md) is separate.

The dashboard has no sign-in. Keep it local. Use `-- --crm` after the Streamlit command only when you intend to open and potentially modify the configured CRM.

## Architecture

```mermaid
flowchart TD
    W[Website or Instagram] --> A[FastAPI capture only]
    A --> I[Validate, deduplicate and record]
    G[Explicit LangGraph invocation] --> I
    I --> DB[(SQLite CRM)]
    I -->|Graph path| P{Eligible for qualification?}
    P -->|Unlinked| Q[Review queue]
    P -->|Opted out or closed| B[Stop]
    P -->|New or qualifying| E[Qualification and evidence checks]
    E <-->|Eligible text only| M[Gemini or offline mock]
    E --> S[Deterministic score]
    S --> R[Routing safeguards]
    P -->|Already scored or follow-up| R
    R --> H[Human handover]
    R --> D[Simulated invitation, follow-up or park]
    H --> DB
    D --> DB
    Q --> DB
    DB <--> U[Streamlit review and manual handover]
```

[FastAPI](src/main.py) persists intake. It does not launch a background workflow. The [graph](src/graph/workflow.py) accepts the same submission directly or resumes an existing event. Each stage commits separately. The [CRM](src/database/__init__.py) validates status changes, and [routing](src/services/routing.py) checks prior actions before creating another draft.

### Run one lead through the graph offline

Run this Python example from the repository root using the virtual environment. It creates a temporary CRM and injects a structured test double. The second invocation replays the same event.

```python
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock

from src.database import create_db_engine, init_db
from src.graph.tracing import invoke_workflow
from src.graph.workflow import build_graph
from src.models.qualification import Extraction

facts = dict.fromkeys(Extraction.model_fields)
facts.update(need="CRM demo", timeline="today", budget="$500", decision_maker="I decide")
model = Mock()
model.invoke.return_value = facts
event = {"source": "website", "payload": {
    "event_id": "demo-1", "email": "alex@example.invalid",
    "message": "I decide. CRM demo today, $500.",
}}
with TemporaryDirectory() as folder:
    engine = create_db_engine(f"sqlite:///{Path(folder).as_posix()}/demo.db")
    try:
        graph = build_graph(init_db(engine), model=model)
        for _ in range(2):
            result = invoke_workflow(graph, event, offline=True)
            print(result["score"], result["action"])
    finally:
        engine.dispose()
```

Expected output is `Hot consultation` followed by `Hot duplicate`. The default is revised v2. Pass `prompt_version="v1"` to `build_graph` for the earlier prompt.

## Evaluation records

- [Original live v1 and v2](evaluation/reports/live.md) · [JSON](evaluation/reports/live.json)
- [Revised v2 live regression](evaluation/reports/regression.md) · [JSON](evaluation/reports/regression.json)
- [Scripted offline run](evaluation/reports/simulated.md) · [JSON](evaluation/reports/simulated.json)

The webhook endpoints lack sender authentication and Meta subscription verification. Keep them private. Treat CRM files as sensitive even when operational logs omit message text.

[MIT license](LICENSE)
