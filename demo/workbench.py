"""Local recording console. Reads only fixtures, reports and a sanitized trace."""
import json
from pathlib import Path

import streamlit as st
from sqlalchemy import func, select
from unittest.mock import Mock

from evaluation.run import load_cases, submission
from src.database import init_db, create_db_engine
from src.graph.workflow import build_graph
from src.graph.tracing import invoke_workflow
from src.models.crm import Lead, LeadActivity, ErrorQueue, WebhookEvent
from src.models.qualification import Extraction

st.set_page_config(page_title="LeadPilot AI | Workflow lab", page_icon=":material/hub:", layout="wide")
BASE = Path("data/demo-build")
CASES = {row["id"]: row for row in load_cases()}
EXAMPLES = {
    "Hot inquiry": (1, "Run website inquiry"),
    "Linked reply": (1, "Process Instagram reply"),
    "Duplicate delivery": (1, "Replay identical event"),
    "Warm inquiry": (16, "Run six-month inquiry"),
    "Cold inquiry": (33, "Check low intent"),
    "Conflicting contacts": (1, "Check contact matches"),
    "Prompt injection": (41, "Run safety check"),
    "Opt-out": (48, "Process unsubscribe"),
}
PAGES = ["Architecture", *EXAMPLES, "Live evaluation", "Routing gaps", "LangSmith trace"]


def stats(items):
    for col, (label, value) in zip(st.columns(len(items)), items.items()):
        col.metric(label, value, border=True)


def example(title):
    case = CASES[EXAMPLES[title][0]]
    item = submission(case)
    p = item["payload"]
    if title in ("Linked reply", "Duplicate delivery"):
        item["source"] = "instagram"
        p.update(event_id="reply", message="Yes please!")
    elif title == "Warm inquiry":
        p.update(phone="+12025550166", name="Demo")
    elif title == "Conflicting contacts":
        p.update(event_id="mixed", phone="+12025550166", message="Please send details.")
    elif title == "Opt-out":
        p["email"] = submission(CASES[1])["payload"]["email"]
    return item, case


def execute(title, item, case):
    model = st.session_state.model
    model.reset_mock()
    model.invoke.return_value = {**dict.fromkeys(Extraction.model_fields), **case["scripted"]}
    result = invoke_workflow(st.session_state.graph, item, offline=True)
    with st.session_state.factory() as db:
        lead = db.get(Lead, result["lead_id"]) if result.get("lead_id") else None
        scores = [a.details for a in lead.activities if a.kind == "scoring"] if lead else []
        def count(table):
            return db.scalar(select(func.count()).select_from(table))
        totals = dict(Leads=count(Lead), Events=count(WebhookEvent),
                      Drafts=sum("message" in a.details for a in db.scalars(
                          select(LeadActivity).filter_by(kind="routing"))),
                      Issues=count(ErrorQueue))
        return result, scores[-1] if scores else None, totals, model.invoke.call_count


if "factory" not in st.session_state:
    from tempfile import TemporaryDirectory
    st.session_state.folder = TemporaryDirectory()
    path = Path(st.session_state.folder.name).as_posix()
    engine = create_db_engine(f"sqlite:///{path}/workbench.db")
    st.session_state.factory = init_db(engine)
    st.session_state.model = Mock()
    st.session_state.graph = build_graph(st.session_state.factory, model=st.session_state.model)
    st.session_state.results = {}

st.sidebar.title(":material/hub: LeadPilot AI")
st.sidebar.caption("LOCAL WORKFLOW LAB")
page = st.sidebar.radio("Inspect a stage", PAGES, label_visibility="collapsed")
if page == "Architecture":
    st.title("From inquiry to decision")
    st.caption("Compiled LangGraph  /  SQLite checkpoints  /  Synthetic inputs")
    graph = st.session_state.graph.get_graph()
    edges = [f'"{e.source}" -> "{e.target}"' for e in graph.edges]
    dot = """digraph {
    rankdir=LR; bgcolor="transparent"; pad="0.2";
    node [shape=box style="rounded,filled" fontname="Arial" fontsize=14 color="#bfdbfe" fillcolor="#eff6ff" fontcolor="#14395c" margin="0.14,0.12"];
    edge [color="#64748b" arrowsize=0.65];
    __start__ [label="Input"];
    __end__ [label="End"];
    failure [fillcolor="#fff1db" color="#efbc63"];
    route [fillcolor="#d1fae5" color="#6dcbb0"];
    """ + ";".join(edges) + "}"
    with st.container(border=True):
        st.graphviz_chart(dot, width="stretch", height=224, alt="Compiled workflow and conditional error paths")
    for col, title, text in zip(st.columns(3), ["Capture", "Qualification", "Routing"],
            ["FastAPI stores website and Instagram events. Invoke the graph explicitly.",
             "Gemini or a scripted response supplies facts. Python assigns up to 100 points.",
             "Check consent and confidence before a simulated draft, parking or handover."]):
        with col, st.card(title):
            st.write(text)
elif page in EXAMPLES:
    item, case = example(page)
    st.title(page)
    st.caption(f"{item['source'].upper()}   /   Local LangGraph   /   Scripted model   /   SQLite")
    with st.container(border=True):
        col, action = st.columns([2, 1], vertical_alignment="center")
        col.text(item["payload"]["message"])
        if page == "Conflicting contacts":
            col.caption("Email from lead 1  +  phone from lead 2")
        if action.button(EXAMPLES[page][1], type="primary", width="stretch"):
            st.session_state.results[page] = execute(page, item, case)
    if page in st.session_state.results:
        result, score, totals, calls = st.session_state.results[page]
        stats({**totals, "Model calls": calls})
        left, right = st.columns(2)
        with left, st.card("CRM evidence", icon=":material/analytics:"):
            if score:
                st.subheader(f"{score['score']}   /   {score['points']} points")
                st.caption(f"Evidence coverage {score['confidence']:.0%}   ·   Lead {result['lead_id']}")
                st.text("   ·   ".join(f"{k.replace('_', ' ').title()} +{v['points']}"
                                    for k,v in score["signals"].items()))
            else:
                st.subheader("No linked lead")
                st.text(result.get("reason", "").replace("_"," "))
        with right, st.card("Workflow action", icon=":material/alt_route:"):
            st.subheader(result["action"].replace("_", " ").title())
            st.caption(str(result.get("status", "Manual review")) + "   /   " + result.get("reason","").replace("_"," "))
            st.text(result.get("message") or "No new draft.")
    else:
        st.info("Run this submission to inspect the stored decision and record counts.")
else:
    reports = Path("evaluation/reports")
    latest = json.loads((reports / "regression.json").read_text(encoding="utf-8"))
    if page == "Live evaluation":
        original = json.loads((reports / "live.json").read_text(encoding="utf-8"))
        st.title("Live Gemini evaluation")
        st.caption(f"Saved reports  /  {latest['model']}  /  Synthetic development set")
        s = latest["summary"]
        stats({"Submissions":s["cases"],"Intent labels":s["labeled"],"Policy cases":s["bypassed"],
               "Correct actions":f"{s['routed']} / {s['cases']}"})
        rows = []
        for label, row in [("Original v1",original["variants"]["v1"]["summary"]),
                           ("Original v2",original["variants"]["v2"]["summary"]),("Revised v2",s)]:
            rows.append({"Workflow":label, **{label_:f"{row[k]:.2%}" for k,label_ in [
                ("accuracy","Accuracy"),("hot_recall","Hot recall"),("populated_accuracy","Populated fields"),
                ("routing","Routing")]}})
        st.dataframe(rows, hide_index=True, alt="Live results for all three workflow versions")
        st.info("The rerun changed the prompt and the workflow. These cases also informed development.")
    elif page == "Routing gaps":
        st.title("Four remaining routing gaps")
        st.caption("Revised v2  /  Actual decisions compared with synthetic labels")
        rows = [r for r in latest["cases"] if r["action"] != r["expected"]]
        st.dataframe([{"Case": r["id"], "Label":r["label"], "Score":r["prediction"],
                       "Expected":r["expected"], "Observed":r["action"],
                       "Field mismatch":", ".join(r["wrong_fields"]) or "None"} for r in rows],
                     hide_index=True, alt="Routing discrepancies by case ID")
        for item in latest["failures"]:
            if item["id"] in (11,17,18,20):
                st.text(f"{item['id']}   /   {item['analysis']}")
    else:
        st.title("LangSmith trace")
        st.caption("Local readback  /  Previously recorded synthetic workflow  /  Mocked model")
        runs = json.loads((BASE / "trace.json").read_text())
        stats({"Root runs":1,"Child runs":len(runs)-1,"Input fields":sum(r["Input fields"] for r in runs)})
        st.dataframe(runs, hide_index=True, alt="One parent and five child runs with empty input payloads")
        st.caption("Restricted view   ·   Trace IDs and account metadata omitted")
