"""Render live observations only. Does not contact Gemini or read credentials."""
import json
from collections import Counter
from math import ceil

from evaluation.live import CHECKPOINT, VERSIONS
from evaluation.run import LABELS, ROOT, load_cases, metrics, ratio
from src.services.scoring import evaluate


def summarize(rows):
    if not rows:
        return {}
    result = metrics(rows)
    labeled = [r for r in rows if r["label"]]
    n = len(labeled)
    result.update(
        cases=len(rows), labeled=n, bypassed=sum(not r["calls"] for r in rows),
        correct=sum(r["prediction"] == r["label"] for r in labeled),
        routed=sum(r["action"] == r["expected"] for r in rows),
        field_errors=dict(Counter(f for r in rows for f in r["wrong_fields"])),
        route_errors=dict(Counter(f"{r['expected']} -> {r['action']}" for r in rows
                                  if r["expected"] != r["action"])),
        missed_hot=[r["id"] for r in labeled if r["label"] == "Hot" and r["prediction"] != "Hot"],
        intent_routing=ratio(sum(r["action"] == r["expected"] for r in labeled), n),
    )
    result["accuracy"] = ratio(result["correct"], n)
    return result


def usage(requests):
    times = sorted(r["ms"] for r in requests if r["status"] == 200)
    return {
        "attempts": len(requests), "successful": len(times),
        "http_429": sum(r["status"] == 429 for r in requests),
        "statuses": dict(Counter(str(r["status"]) for r in requests)),
        "tokens": dict(sum_counters(r.get("usage", {}) for r in requests)),
        "mean_request_ms": round(sum(times)/len(times), 2) if times else None,
        "p95_request_ms": times[ceil(len(times)*0.95)-1] if times else None,
    }


def sum_counters(items):
    result = Counter()
    for item in items:
        result.update(item)
    return result


def diagnose(row, case):
    issues = []
    if row["label"] and row["label"] != row["prediction"]:
        issues.append(f"{row['label']} -> {row['prediction']}")
    if row["action"] != row["expected"]:
        issues.append(f"{row['expected']} -> {row['action']}")
    if row["wrong_fields"]:
        issues.append("field mismatch: " + ", ".join(row["wrong_fields"]))
    if not issues:
        return None
    note = "Review policy or workflow outcome."
    if row["label"]:
        gold = evaluate({**case["gold"], "email": "case@example.invalid"})
        route = ("handover" if gold.needs_review else
                 {"Hot": "consultation", "Warm": "follow_up", "Cold": "park"}[gold.score])
        if gold.score != row["label"] or route != row["expected"]:
            note = (f"Even with gold facts the rubric yields {gold.score} ({gold.points}/100), "
                    f"{route}. Check labels and deterministic rules.")
        elif row["wrong_fields"]:
            note = ("Gold facts restore the expected decision." if len(issues) > 1 else
                    "Exact extraction differs without changing the decision.")
    return dict(id=case["id"], differences=issues, analysis=note)


def comparison(variants):
    left, right = (variants[v] for v in VERSIONS)
    rows = {r["id"]: r for r in left["cases"]}
    changed = {"classification": [], "routing": [], "extraction_errors": []}
    for r in right["cases"]:
        other = rows.get(r["id"])
        if not other:
            continue
        for field, key in (("classification", "prediction"), ("routing", "action"),
                           ("extraction_errors", "wrong_fields")):
            if r[key] != other[key]:
                changed[field].append(r["id"])
    deltas = {}
    for key in ("accuracy", "hot_recall", "extraction", "populated_accuracy", "routing"):
        a, b = left["paired"].get(key), right["paired"].get(key)
        if a is not None and b is not None:
            deltas[key] = round(100 * (b-a), 2)
    return dict(changed_ids=changed, v2_minus_v1_percentage_points=deltas)


def report(data):
    cases = {c["id"]: c for c in load_cases()}
    paired = set.intersection(*({r["id"] for r in data["rows"][v]} for v in VERSIONS))
    variants = {}
    for v in VERSIONS:
        rows = sorted(data["rows"][v], key=lambda r: r["id"])
        variants[v] = dict(
            summary=summarize(rows),
            paired=summarize([r for r in rows if r["id"] in paired]),
            usage=usage([r for r in data["requests"] if r["version"] == v]),
            incomplete=sorted(cases.keys() - {r["id"] for r in rows}),
            failures=[issue for r in rows if (issue := diagnose(r, cases[r["id"]]))],
            cases=rows,
        )
    return dict(simulated=False, synthetic=True, model=data["model"], started=data["started"],
                fingerprint=data["fingerprint"], stop=data["stop"], paired_ids=sorted(paired),
                variants=variants, comparison=comparison(variants),
                requests=data["requests"], usage=usage(data["requests"]),
                estimated_cost_usd=0, cost_basis="Confirmed free-tier project, not invoice data")


def pct(value):
    return "n/a" if value is None else f"{value:.2%}"


def render(result):
    lines = ["# Live Gemini evaluation on synthetic leads", "",
             f"Model `{result['model']}`. Started {result['started']}.",
             f"Stop reason: {result['stop'] or 'schedule completed'}.",
             f"Matched submissions: {len(result['paired_ids'])} of 50.",
             "", "## Like-for-like comparison", "",
             "| Prompt | Intent cases | Accuracy | Hot recall | Extraction | Populated | Routing | Intent routing |",
             "|---|---:|---:|---:|---:|---:|---:|---:|"]
    for v, run in result["variants"].items():
        s = run["paired"]
        if s:
            values = " | ".join(pct(s[k]) for k in (
                "accuracy", "hot_recall", "extraction", "populated_accuracy", "routing", "intent_routing"))
            lines.append(f"| {v} | {s['labeled']} | {values} |")
    comparison_data = result["comparison"]
    lines += ["", "V2 minus v1 in percentage points (matched cases only):"]
    for key, value in comparison_data["v2_minus_v1_percentage_points"].items():
        lines.append(f"- {key.replace('_', ' ').title()} {value:+.2f}")
    lines += ["", "Matched case IDs with changed outcomes:"]
    for key, ids in comparison_data["changed_ids"].items():
        lines.append(f"- {key.replace('_', ' ').title()}: {', '.join(map(str, ids)) or 'none'}")
    lines += ["", "Actual workflow outcomes. Only matched IDs enter the comparison above. "
              "The per-variant tables below include every completed case for that prompt.",
              "", "The 40 intent cases have Hot, Warm or Cold labels. IDs 41-50 have action labels only "
              "and bypass inference by design. Routing includes both groups. Intent routing excludes bypasses.",
              "", "Extraction uses exact matches on eight persisted slots per intent case, including nulls. "
              "Populated uses only nonempty gold slots. The structured intake email is excluded. "
              "Quote boundaries can affect exact matches. These synthetic results do not estimate production accuracy.",
              "", "Latency excludes deliberate pacing. Request latency covers successful Gemini calls. "
              "Workflow latency includes policy bypasses. Tokens come from Gemini usage metadata.",
              "", f"Total reported tokens: {result['usage']['tokens'].get('totalTokenCount', 0)}. "
              "Estimated API cost $0 on the confirmed free tier. No billing records were queried."]
    for v, run in result["variants"].items():
        s, u = run["summary"], run["usage"]
        lines += ["", f"## {v} results", "",
                  f"Incomplete IDs: {', '.join(map(str, run['incomplete'])) or 'none'}.",
                  f"Requests: {u['attempts']} attempts, {u['successful']} HTTP 200, {u['http_429']} HTTP 429."]
        if not s:
            continue
        lines += [f"Classification: {s['correct']}/{s['labeled']} ({pct(s['accuracy'])}). "
                  f"Routing: {s['routed']}/{s['cases']} ({pct(s['routing'])}). "
                  f"Hot recall: {pct(s['hot_recall'])}.",
                  f"Extraction: {pct(s['extraction'])} over {s['slots']} slots, "
                  f"{pct(s['populated_accuracy'])} over {s['populated']} populated slots.",
                  "", f"Mean / p95 workflow latency: {s['latency_ms']['mean']} / {s['latency_ms']['p95']} ms. "
                  f"Gemini: {u['mean_request_ms']} / {u['p95_request_ms']} ms.",
                  "Tokens: " + ", ".join(f"{k} {n}" for k, n in u["tokens"].items()),
                  "", "| Actual / predicted | Hot | Warm | Cold | Unscored | Precision | Recall |",
                  "|---|---:|---:|---:|---:|---:|---:|"]
        for label in LABELS:
            counts = " | ".join(map(str, s["matrix"][label].values()))
            m = s["classes"][label]
            lines.append(f"| {label} | {counts} | {pct(m['precision'])} | {pct(m['recall'])} |")
        lines += ["", "### Failure analysis", "",
                  "Field mismatches: " + (", ".join(f"{k} {n}" for k, n in s["field_errors"].items()) or "none"),
                  "", "Routing misses: " + (", ".join(f"{k} ({n})" for k, n in s["route_errors"].items()) or "none"),
                  "", "Missed Hot IDs: " + (", ".join(map(str, s["missed_hot"])) or "none"), ""]
        for issue in run["failures"]:
            lines.append(f"- Case {issue['id']} ({', '.join(issue['differences'])}). {issue['analysis']}")
    return "\n".join(lines) + "\n"


def write(data, folder=ROOT / "reports"):
    result = report(data)
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "live.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    (folder / "live.md").write_text(render(result), encoding="utf-8")


if __name__ == "__main__":
    write(json.loads(CHECKPOINT.read_text(encoding="utf-8")))
