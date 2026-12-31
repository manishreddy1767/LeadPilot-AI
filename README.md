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
