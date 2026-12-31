"""Read only a specified existing metadata trace. No generation or write API."""
import json
import sys
from pathlib import Path
from uuid import UUID

import httpx
from dotenv import dotenv_values

from src.graph.tracing import HOSTS

ROOT = Path(__file__).resolve().parents[1]
NODES = ["LeadPilot.workflow", "capture", "qualify", "score_lead", "route", "finish"]


def fetch(trace):
    trace = str(UUID(trace))
    env = dotenv_values(ROOT / ".env")
    host = env["LANGSMITH_ENDPOINT"].rstrip("/")
    if host not in HOSTS:
        raise ValueError("Unexpected endpoint")
    headers = {"x-api-key": env["LANGSMITH_API_KEY"]}
    if env.get("LANGSMITH_WORKSPACE_ID"):
        headers["x-tenant-id"] = env["LANGSMITH_WORKSPACE_ID"]
    fields = ["name", "id", "trace_id", "parent_run_id", "inputs", "outputs", "start_time", "end_time"]
    with httpx.Client(base_url=host, headers=headers, timeout=20) as client:
        response = client.post("/runs/query", json={"trace": trace, "select": fields, "limit": 10})
        if response.status_code != 200:
            raise ValueError("Trace read rejected")
        rows = response.json()["runs"]
    safe = []
    if sorted(r["name"] for r in rows) != sorted(NODES):
        raise ValueError("Unexpected nodes")
    for name in NODES:
        row = next(r for r in rows if r["name"] == name)
        if (row["trace_id"] != trace or row.get("inputs") not in ({}, None) or row["outputs"] != {"outcome":"complete"}
                or (row["id"] if name == NODES[0] else row["parent_run_id"]) != trace):
            raise ValueError("Unexpected metadata")
        from datetime import datetime
        ms = (datetime.fromisoformat(row["end_time"]) - datetime.fromisoformat(row["start_time"])).total_seconds()*1000
        safe.append({"Run": name, "Outcome": row["outputs"]["outcome"], "Input fields": len(row.get("inputs") or {}),
                     "Duration (ms)": round(ms, 2)})
    target = ROOT / "data/demo-build/trace.json"
    target.write_text(json.dumps(safe, indent=2), encoding="utf-8")
    print("Verified metadata", len(safe), "runs")


if __name__ == "__main__":
    try:
        fetch(sys.argv[1])
    except Exception as exc:
        raise SystemExit("Read failed: " + type(exc).__name__) from None
