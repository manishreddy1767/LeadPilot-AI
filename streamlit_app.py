import json
import os
import sys
from collections import Counter
from pathlib import Path

import pandas as pd
import streamlit as st
from sqlalchemy.exc import SQLAlchemyError

from src.database import create_db_engine, init_db
from src.models.crm import LeadStatus as S
from src.services.dashboard import ELIGIBLE, REASONS, handover, review_reason, seed_demo, snapshot

st.set_page_config(page_title="LeadPilot AI | Lead operations", layout="wide",
                   page_icon=":material/radar:")
ROOT = Path(__file__).parent


@st.cache_resource
def connect(path):
    engine = create_db_engine(f"sqlite:///{path}" if path else None)
    factory = init_db(engine)
    if path:
        seed_demo(factory)
    return factory


def table(rows, alt):
    if rows:
        st.dataframe(rows, hide_index=True, alt=alt)
    else:
        st.caption("No records in this view.")


def metrics(values):
    for col, (label, value) in zip(st.columns(len(values)), values.items()):
        col.metric(label, value, border=True)


def distribution(title, values, labels):
    counts = Counter(values)
    data = pd.DataFrame({"Group": labels, "Leads": [counts[k] for k in labels]})
    with st.card(title):
        st.echarts_chart({
            "dataset": {"source": data}, "grid": {"left": 120, "right": 35, "top": 5, "bottom": 20},
            "xAxis": {"type": "value", "minInterval": 1},
            "yAxis": {"type": "category", "inverse": True},
            "series": [{"type": "bar", "encode": {"x": "Leads", "y": "Group"},
                        "barMaxWidth": 22, "itemStyle": {"borderRadius": 4},
                        "label": {"show": True, "position": "right"}}],
        }, height=225, alt=", ".join(f"{label} {counts[label]}" for label in labels))


def evaluation():
    report = json.loads((ROOT / "evaluation/reports/simulated.json").read_text())
    st.info("Simulated results from 50 synthetic submissions with fixed model replies. "
            "These figures do not measure live model accuracy.")
    rows = []
    for version, run in report["variants"].items():
        s = run["summary"]
        rows.append({"Prompt": version, "Hot recall": f"{s['hot_recall']:.1%}",
                     "Extraction": f"{s['extraction']:.1%}", "Routing": f"{s['routing']:.1%}",
                     "Identity": f"{s['deduplication']:.1%}", "Mean ms": s["latency_ms"]["mean"],
                     "Est. USD": f"{s['estimated_usd']:.6f}"})
    table(rows, "Simulated accuracy, latency and estimated cost by prompt")
    version = st.segmented_control("Prompt", list(report["variants"]), default="v1", required=True)
    run = report["variants"][version]
    st.subheader("Classification")
    table([{"Actual": k, **v} for k, v in run["summary"]["matrix"].items()],
          "Actual rows and predicted columns for the 40 intent cases")
    st.subheader("Cases to investigate")
    table([{"Case": f["id"], "Difference": ", ".join(f["differences"]), "Analysis": f["analysis"]}
           for f in run["failures"]], "Case differences and contributing factors")


demo = "--crm" not in sys.argv
path = os.getenv("LEADPILOT_DEMO_PATH", str(ROOT / "data/dashboard-demo.db")) if demo else None
st.sidebar.title(":material/radar: LeadPilot AI")
st.sidebar.caption("Synthetic demo  /  SQLite" if demo else "Configured CRM  /  SQLite")
view = st.sidebar.selectbox("Workspace", ["Pipeline", "Lead details", "Human review", "Follow-ups",
                                         "Evaluation"])
st.title(view)
if view == "Evaluation":
    evaluation()
    st.stop()

try:
    sessions = connect(path)
    leads, followups, errors = snapshot(sessions)
except SQLAlchemyError:
    st.error("Unable to read the local CRM. Check the SQLite file and permissions.")
    st.stop()

if notice := st.session_state.pop("notice", None):
    st.success(notice)
st.sidebar.divider()
search = st.sidebar.text_input("Find by name or ID").strip().casefold()
scores = ["Hot", "Warm", "Cold", "Unscored"]
statuses = [s.value for s in S]
selected = st.sidebar.multiselect("Lead score", scores)
states = st.sidebar.multiselect("Status", statuses)
sources = st.sidebar.multiselect("Channel", sorted({l.source for l in leads}))
leads = [l for l in leads if (not selected or (l.score or "Unscored") in selected)
         and (not states or l.status in states) and (not sources or l.source in sources)
         and (not search or search in (l.name or "").casefold() or search == str(l.id))]
by_id = {l.id: l for l in leads}
review = [l for l in leads if review_reason(l)]
st.caption(f"{len(leads)} matching leads  /  All times UTC  /  No external messages")
if view == "Pipeline":
    metrics({"Total leads": len(leads), "Hot": sum(l.score == "Hot" for l in leads),
             "Human review": len(review), "Opted out": sum(l.status == S.OPTED_OUT for l in leads)})
    left, right = st.columns(2)
    with left:
        distribution("Lead score", [l.score or "Unscored" for l in leads], scores)
    with right:
        distribution("Lifecycle status", [l.status for l in leads], statuses)
    st.subheader("Lead register")
    table([{"ID": l.id, "Name": l.name or "Unnamed", "Channel": l.source,
            "Score": l.score or "Unscored", "Status": l.status.value,
            "Confidence": f"{l.confidence:.0%}" if l.confidence is not None else "-",
            "Owner": l.owner or "Unassigned", "Updated": l.updated_at} for l in leads],
          "Filtered leads with status, score and owner")
elif view == "Follow-ups":
    st.subheader("CRM schedule")
    table([{"Lead": f.lead_id, "Channel": f.channel, "Scheduled": f.scheduled_at, "Sent": f.sent_at,
            "State": "Recorded" if f.sent_at else "Scheduled" if by_id[f.lead_id].status in ELIGIBLE else "On hold"}
           for f in followups if f.lead_id in by_id], "Recorded and scheduled follow-ups")
    st.subheader("Simulated conversations")
    table([{"Lead": l.id, "Time": a.created_at, "Action": a.details["action"],
            "Draft": a.details["message"]} for l in leads for a in l.activities
           if a.kind == "routing" and a.details.get("message")], "Local drafts without delivery")
else:
    if view == "Human review":
        table([{"ID": l.id, "Name": l.name, "Reason": review_reason(l), "Status": l.status.value}
               for l in review], "Leads requiring attention")
        st.subheader("Unresolved intake and workflow issues")
        st.caption("Unlinked issues remain visible across filters.")
        table([{"Issue": e.id, "Lead": e.lead_id, "Event": e.webhook_id, "Attempts": e.attempts,
                "Category": e.message if e.message in {"ambiguous_contact", "missing_contact"} else "Processing error"}
               for e in errors if not e.lead_id or e.lead_id in by_id], "Open CRM issues")
        leads = review
    if not leads:
        st.info("No matching leads. Try clearing the filters.")
        st.stop()
    key = st.selectbox("Inspect lead", [l.id for l in leads],
                       format_func=lambda i: f"#{i}   {by_id[i].name or 'Unnamed'}")
    lead = by_id[key]
    left, right = st.columns([3, 2])
    with left, st.card("Qualification"):
        st.text(f"{lead.source} / {lead.status.value} / {lead.score or 'Unscored'}")
        st.text(lead.scoring_reason or "Awaiting score")
        confidence = f"{lead.confidence:.0%}" if lead.confidence is not None else "Pending"
        st.text(f"Confidence {confidence} / Owner {lead.owner or 'Unassigned'}")
        table([{"Field": field.replace("_", " ").title(), "Value": str(lead.qualification[field])}
               for field in ("need", "budget", "timeline", "decision_maker", "company", "location")
               if lead.qualification.get(field)], "Extracted qualification details")
        st.caption(f"Email {'on file' if lead.email else 'missing'} / Phone {'on file' if lead.phone else 'missing'}")
    with right, st.card("Manual handover"):
        if lead.status not in ELIGIBLE or lead.qualification.get("opted_out"):
            st.info("Only scored leads and leads in follow-up can be handed over.")
        else:
            with st.form(f"handover-{key}-{lead.version}"):
                reason = st.selectbox("Review reason", REASONS, index=None)
                confirm = st.checkbox(f"Move lead #{key} to Handed Over")
                submitted = st.form_submit_button("Confirm handover", type="primary")
            if submitted:
                if not confirm or not reason:
                    st.warning("Choose a reason and confirm the selected lead.")
                else:
                    try:
                        handover(sessions, key, lead.version, reason, confirmed=confirm)
                    except (ValueError, SQLAlchemyError):
                        st.error("Handover could not be confirmed. Refresh and check the lead status.")
                    else:
                        st.session_state.notice = f"Lead #{key} handed over. No message sent."
                        st.rerun()
    related = [f for f in followups if f.lead_id == key]
    if related:
        st.subheader("Follow-ups")
        table([{"Channel": f.channel, "Scheduled": f.scheduled_at, "Sent": f.sent_at}
               for f in related], "Follow-up history for selected lead")
    st.subheader("Activity history")
    table([{"Time": a.created_at, "Event": a.kind.replace("_", " "),
            "Details": a.details.get("reason") or a.details.get("action") or a.details.get("status")
            or ", ".join(a.details.get("fields", [])) or a.details.get("score") or "-"}
           for a in reversed(lead.activities)], "Latest activity first")
