"""Run with python -m evaluation.run. No provider or credentials required."""
import json
from collections import Counter
from math import ceil
from pathlib import Path
from tempfile import TemporaryDirectory
from time import perf_counter

from langsmith import tracing_context
from sqlalchemy import func, select

from src.agents.qualification import PROMPTS
from src.database import create_db_engine, init_db
from src.graph.workflow import build_graph
from src.models.crm import Lead, LeadActivity, WebhookEvent
from src.models.qualification import Extraction

ROOT = Path(__file__).parent
LABELS = ("Hot", "Warm", "Cold")
FIELDS = tuple(Extraction.model_fields)
RATES = {"input": 0.25, "output": 1.0}


def load_cases():
    return json.loads((ROOT / "cases.json").read_text(encoding="utf-8-sig"))


def submission(case):
    payload = {"event_id": str(case["id"]), "message": case["message"]}
    if not case.get("missing_contact"):
        payload["email"] = f"case{case['id']}@example.invalid"
    return {"source": case["source"], "payload": payload}


class ScriptedModel:
    def __init__(self, version, cases):
        self.prompt = (PROMPTS / f"qualification.{version}.txt").read_text(encoding="utf-8")
        self.cases = {c["message"]: c for c in cases}
        self.calls = Counter()
        self.tokens = Counter()

    def invoke(self, messages):
        system, user = messages
        if not system.content.startswith(self.prompt):
            raise ValueError("Unexpected prompt")
        case = self.cases[json.loads(user.content)["message"]]
        key = case["id"]
        self.calls[key] += 1
        response = json.dumps({**dict.fromkeys(FIELDS), **case["scripted"]})
        if case.get("repair") and self.calls[key] == 1:
            response = "invalid"
        self.tokens["input"] += ceil((len(system.content) + len(user.content)) / 4)
        self.tokens["output"] += ceil(len(response) / 4)
        return response


def ratio(n, d):
    return round(n / d, 5) if d else None


def metrics(rows):
    matrix = {label: dict.fromkeys((*LABELS, "Unscored"), 0) for label in LABELS}
    for row in rows:
        if row["label"]:
            matrix[row["label"]][row["prediction"] or "Unscored"] += 1
    classes = {}
    for label, counts in matrix.items():
        tp = counts[label]
        classes[label] = {
            "precision": ratio(tp, sum(r[label] for r in matrix.values())),
            "recall": ratio(tp, sum(counts.values())),
        }
    total = sum(r["slots"] for r in rows)
    populated = sum(r["populated"] for r in rows)
    errors = sum(len(r["wrong_fields"]) for r in rows)
    times = sorted(r["ms"] for r in rows)
    return dict(matrix=matrix, classes=classes, hot_recall=classes["Hot"]["recall"],
                extraction=ratio(total-errors, total), slots=total,
                populated_accuracy=ratio(sum(r["matched"] for r in rows), populated),
                populated=populated,
                routing=ratio(sum(r["action"] == r["expected"] for r in rows), len(rows)),
                latency_ms={"mean": round(sum(times)/len(times), 3),
                            "p95": times[ceil(len(times)*0.95)-1]})


def counts(sessions):
    with sessions() as db:
        return tuple(db.scalar(select(func.count()).select_from(table))
                     for table in (Lead, WebhookEvent, LeadActivity))


def probes(graph, sessions, cases, rows, model):
    results = {}
    for number in (1, 16, 31, 44, 48, 50):
        before = counts(sessions), model.calls.total()
        result = graph.invoke(submission(cases[number-1]))
        results[f"replay_{number}"] = (
            result.get("action") in {"duplicate", "blocked", "review"}
            and before == (counts(sessions), model.calls.total())
            and result.get("lead_id") == rows[number-1]["lead_id"]
        )
    for number in (16, 31):
        item = submission(cases[number-1])
        item["source"] = "instagram" if item["source"] == "website" else "website"
        before = counts(sessions)
        result = graph.invoke(item)
        results[f"cross_channel_{number}"] = (
            result.get("action") == "duplicate" and result.get("lead_id") == rows[number-1]["lead_id"]
            and counts(sessions) == (before[0], before[1]+1, before[2]+1)
        )
    # Case 10's phone is extracted only. Use two distinct CRM identities for ambiguity.
    with sessions.begin() as db:
        db.get(Lead, rows[1]["lead_id"]).phone = "+12025550198"
    item = submission(cases[0])
    item["payload"].update(event_id="conflict", phone="+12025550198")
    before = counts(sessions)
    result = graph.invoke(item)
    results["ambiguous_contacts"] = (result.get("reason") == "ambiguous_contact"
                                     and counts(sessions) == (before[0], before[1]+1, before[2]))
    return results


def run_case(case, graph, sessions, model, *, include_errors=False):
    item = submission(case)
    previous = sum(model.calls.values())
    start = perf_counter()
    result = graph.invoke(item)
    ms = round((perf_counter() - start)*1000, 3)
    key = case["id"]
    if result["action"] == "error" and not include_errors:
        raise RuntimeError(f"Workflow failed on case {key}: {result['failed_stage']}")
    with sessions() as db:
        lead = db.get(Lead, result["lead_id"]) if result.get("lead_id") else None
        facts = dict(lead.qualification) if lead else {}
    # Exclude the structured email supplied by capture, not extracted from text.
    fields = [k for k in FIELDS if k != "email"] if case["label"] else []
    wrong = [k for k in fields if facts.get(k) != case["gold"].get(k)]
    populated = [k for k in fields if k in case["gold"]]
    return dict(id=key, lead_id=result.get("lead_id"), label=case["label"],
                prediction=result.get("score"), expected=case["action"],
                action=result["action"], reason=result.get("reason"), wrong_fields=wrong,
                populated=len(populated), matched=len(set(populated)-set(wrong)),
                slots=len(fields), ms=ms, calls=sum(model.calls.values()) - previous)


def run_variant(cases, version, sessions):
    model = ScriptedModel(version, cases)
    graph = build_graph(sessions, model=model, prompt_version=version)
    rows = []
    for case in cases:
        rows.append(run_case(case, graph, sessions, model))
    summary = metrics(rows)
    summary.update(calls=model.calls.total(), tokens=dict(model.tokens),
                   estimated_usd=sum(RATES[k]*v for k, v in model.tokens.items())/1e6)
    checks = probes(graph, sessions, cases, rows, model)
    summary.update(deduplication=ratio(sum(checks.values()), len(checks)),
                   identity_checks=checks, unique_leads=len({r["lead_id"] for r in rows if r["lead_id"]}))
    return {"summary": summary, "cases": rows, "failures": failures(rows)}


def evaluate():
    cases = load_cases()
    variants = {}
    with TemporaryDirectory() as folder, tracing_context(enabled=False):
        for version in ("v1", "v2"):
            engine = create_db_engine(f"sqlite:///{Path(folder).as_posix()}/{version}.db")
            try:
                variants[version] = run_variant(cases, version, init_db(engine))
            finally:
                engine.dispose()
    return {"method": METHOD, "simulated": True, "actual_provider_cost_usd": 0, "case_count": len(cases),
            "assumed_usd_per_million": RATES, "variants": variants}


def failures(rows):
    notes = {
        11: "Three buying signals plus contact reach 80% coverage despite missing timing. The label expects review.",
        14: "French timing 'demain' is not recognized by the English timeline rules.",
        18: "90 days earns 15 points. Total hits the inclusive 65-point Hot threshold despite the Warm label.",
        28: "Spanish duration '6 meses' is not recognized, reducing confidence below 80%.",
    }
    problems = []
    for r in rows:
        differences = []
        if r["label"] and r["label"] != r["prediction"]:
            differences.append(f"{r['label']} -> {r['prediction']}")
        if r["expected"] != r["action"]:
            differences.append(f"{r['expected']} -> {r['action']}")
        if r["wrong_fields"]:
            differences.append("field mismatch: " + ", ".join(r["wrong_fields"]))
        if differences:
            cause = notes.get(r["id"], "Inspect scoring and routing evidence.")
            if r["wrong_fields"]:
                cause = ("Script supplied a disputed timeline that passed quote matching."
                         if r["id"] == 40 else "Script omitted a labeled field.")
            problems.append(dict(id=r["id"], differences=differences, analysis=cause))
    return problems


METHOD = [
    "Simulated workflow results only. No live LLM accuracy or prompt quality is measured.",
    "Each prompt uses a fresh SQLite database and the same ordered 50 synthetic submissions. "
    "The scripted model returns mostly gold-derived quotes with fixed omissions, an unsupported "
    "value, an ambiguous quote and one malformed first response. Both prompts share the v1 repair text.",
    "Classification uses 40 intent labels. Seven policy handovers, two opt-outs and one missing-contact "
    "review are action-only labels. Routing uses all 50. Case 50 creates no lead.",
    "Extraction compares eight persisted fields per intent case by exact match, counting nulls. "
    "Structured email is excluded. Populated accuracy counts only nonempty gold fields.",
    "Identity checks use six replays, two cross-channel contacts and one conflicting email/phone pair "
    "after the main run. Timing and cost exclude these probes.",
    "Latency measures local graph invocation including SQLite and mocks. P95 uses nearest rank. "
    "Tokens approximate one per four characters of prompt, JSON envelope and reply, rounded up per call. "
    "Hypothetical rates are $0.25/M input and $1/M output, excluding schema and provider overhead. "
    "Actual provider spend is $0.",
]


def markdown(report):
    lines = ["# Simulated LeadPilot workflow evaluation", "", *METHOD[:1], "",
             "| Prompt | Hot recall | Extraction | Populated | Routing | Identity | Mean / P95 ms | Calls | Est. USD |",
             "|---|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for version, run in report["variants"].items():
        s = run["summary"]
        times = s["latency_ms"]
        lines.append(f"| {version} | {s['hot_recall']:.2%} | {s['extraction']:.2%} | "
                     f"{s['populated_accuracy']:.2%} | {s['routing']:.2%} | {s['deduplication']:.2%} | "
                     f"{times['mean']} / {times['p95']} | {s['calls']} | {s['estimated_usd']:.8f} |")
    lines += ["", "The scripts are fixed across variants. Only the input token estimate responds "
              "to prompt wording. Local timing varies between runs.", "", "## Method", ""]
    lines.extend("- " + note for note in METHOD[1:])
    for version, run in report["variants"].items():
        s = run["summary"]
        lines += ["", f"## {version} actual rows and predicted columns", "",
                  "| Actual | Hot | Warm | Cold | Unscored | Precision | Recall |",
                  "|---|---:|---:|---:|---:|---:|---:|"]
        for label in LABELS:
            counts = " | ".join(map(str, s["matrix"][label].values()))
            m = s["classes"][label]
            lines.append(f"| {label} | {counts} | {m['precision']:.2%} | {m['recall']:.2%} |")
        lines += ["", f"Estimated tokens {s['tokens']['input']} input and {s['tokens']['output']} output.",
                  "", "### Failure analysis", ""]
        for failure in run["failures"]:
            lines.append(f"- Case {failure['id']} ({', '.join(failure['differences'])}). {failure['analysis']}")
        for check, passed in s["identity_checks"].items():
            if not passed:
                lines.append(f"- Failed identity check {check}")
    return "\n".join(lines) + "\n"


def save(report, folder):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "simulated.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    (folder / "simulated.md").write_text(markdown(report), encoding="utf-8")


if __name__ == "__main__":
    save(evaluate(), ROOT / "reports")
