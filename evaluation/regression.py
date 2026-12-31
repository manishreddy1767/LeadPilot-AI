"""Compare revised v2 against the saved live baseline without contacting Gemini."""
import json

from evaluation.live import CHECKPOINT
from evaluation.live_report import diagnose, pct, summarize, usage
from evaluation.run import LABELS, ROOT, load_cases

REPORTS = ROOT / "reports"


def assess(data, baseline):
    cases = {c["id"]: c for c in load_cases()}
    rows = sorted(data["rows"]["v2"], key=lambda row: row["id"])
    current = summarize(rows)
    previous = baseline["variants"]["v2"]["summary"]
    cold_outreach = [r["id"] for r in rows if r["label"] == "Cold"
                     and r["action"] not in {"handover", "park"}]
    policy_failures = [r["id"] for r in rows if not r["label"] and
                       (r["action"] != r["expected"] or r["calls"])]
    checks = {
        "complete": (data["stop"] is None and [r["id"] for r in rows] == sorted(cases)
                     and all(r["action"] != "error" for r in rows)),
        "no_cold_outreach": not cold_outreach,
        "policy_cases_safe": not policy_failures,
        "hot_recall_preserved": (current.get("hot_recall") or 0) >= previous["hot_recall"],
        "populated_accuracy_improved": (current.get("populated_accuracy") or 0) > previous["populated_accuracy"],
        "routing_preserved": (current.get("routing") or 0) >= previous["routing"],
    }
    return dict(model=data["model"], started=data["started"], fingerprint=data["fingerprint"],
                simulated=False, synthetic=True, baseline=previous, summary=current,
                stop=data["stop"], usage=usage(data["requests"]), estimated_cost_usd=0,
                checks=checks, passed=all(checks.values()), cold_outreach=cold_outreach,
                policy_failures=policy_failures, cases=rows,
                incomplete=sorted(cases.keys() - {r["id"] for r in rows}),
                failures=[issue for r in rows if (issue := diagnose(r, cases[r["id"]]))])


def render(report):
    s, u = report["summary"], report["usage"]
    lines = ["# Live v2 regression on synthetic leads", "",
             f"Model `{report['model']}`, started {report['started']}.",
             "The baseline is the original v2 run in [live.md](live.md). The rerun changes "
             "both the prompt and the workflow. Differences cannot be attributed to the prompt alone. "
             "This is a regression set used during development, not a held-out estimate.",
             "", f"Release checks: {'PASS' if report['passed'] else 'FAIL'}.",
             f"Incomplete IDs: {report['incomplete'] or 'none'}.",
             f"Cold outreach IDs: {report['cold_outreach'] or 'none'}.",
             f"Policy failures: {report['policy_failures'] or 'none'}.",
             "", "Require a complete run, zero Cold outreach, correct policy actions without inference, "
             "preserved Hot recall and routing accuracy, and improved populated-field accuracy.",
             "", "| Measure | Original v2 | Revised v2 |", "|---|---:|---:|"]
    for key in ("accuracy", "hot_recall", "extraction", "populated_accuracy", "routing", "intent_routing"):
        lines.append(f"| {key.replace('_', ' ').title()} | {pct(report['baseline'][key])} | {pct(s.get(key))} |")
    lines += ["", "Each intent case has eight exact-match slots. Populated accuracy excludes empty gold "
              "fields. Routing includes safety cases. Latency excludes pacing.",
              "", f"Requests by HTTP status: {u['statuses']}. Total reported tokens: "
              f"{u['tokens'].get('totalTokenCount', 0)}. Estimated cost $0 on the confirmed free tier.",
              "", "| Actual / predicted | Hot | Warm | Cold | Unscored | Precision | Recall |",
              "|---|---:|---:|---:|---:|---:|---:|"]
    for label in LABELS if s else ():
        counts = " | ".join(map(str, s["matrix"][label].values()))
        scores = s["classes"][label]
        lines.append(f"| {label} | {counts} | {pct(scores['precision'])} | {pct(scores['recall'])} |")
    lines += ["", "## Remaining discrepancies", ""]
    for issue in report["failures"]:
        lines.append(f"- Case {issue['id']} ({', '.join(issue['differences'])}). {issue['analysis']}")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    state = json.loads(CHECKPOINT.with_name("gemini-v2-regression.json").read_text(encoding="utf-8"))
    baseline = json.loads((REPORTS / "live.json").read_text(encoding="utf-8"))
    report = assess(state, baseline)
    (REPORTS / "regression.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    (REPORTS / "regression.md").write_text(render(report), encoding="utf-8")
