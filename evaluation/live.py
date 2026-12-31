"""Explicitly opted-in live Gemini evaluation. Never imported by the offline runner."""
import argparse
import json
import logging
import time
from collections import Counter
from datetime import UTC, datetime
from hashlib import sha256
from tempfile import TemporaryDirectory

import httpx
from dotenv import dotenv_values
from langsmith import tracing_context

from evaluation.run import ROOT, PROMPTS, load_cases, run_case
from src.database import create_db_engine, init_db
from src.graph.workflow import build_graph
from src.models.qualification import Extraction

MODEL = "gemini-3.5-flash-lite"
VERSIONS = ("v1", "v2")
CHECKPOINT = ROOT / "results" / "gemini-live.json"


class Halt(Exception):
    pass


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    temp.replace(path)


def schedule(cases):
    # Exercise guardrails first, then cycle through all three classes.
    groups = [[c for c in cases if c["label"] == label] for label in ("Hot", "Warm", "Cold")]
    ordered = [c for c in cases if not c["label"]]
    for i in range(max(map(len, groups))):
        ordered.extend(group[i] for group in groups if i < len(group))
    for i, case in enumerate(ordered):
        for version in (VERSIONS if i % 2 == 0 else VERSIONS[::-1]):
            yield version, case


class Gemini:
    config = {"metadata": {"model_version": MODEL}}

    def __init__(self, client, data, path):
        self.client, self.data, self.path = client, data, path
        self.calls = Counter()
        self.stop = None

    def begin(self, version, key):
        self.version, self.key = version, key
        self.attempts = 0
        self.wait = 0.0

    def halt(self, reason):
        self.stop = reason
        raise Halt

    def invoke(self, messages):
        if self.stop:
            raise Halt
        body = {
            "systemInstruction": {"parts": [{"text": messages[0].content}]},
            "contents": [{"role": "user", "parts": [{"text": messages[1].content}]}],
            "generationConfig": {"responseMimeType": "application/json", "temperature": 0,
                                 "responseJsonSchema": Extraction.model_json_schema(),
                                 "maxOutputTokens": 1024},
        }
        while self.attempts < 3:
            before = time.perf_counter()
            remaining = self.data.get("last_start", 0) + 12.1 - time.time()
            if remaining > 0:
                time.sleep(remaining)
            self.wait += time.perf_counter() - before
            self.data["last_start"] = time.time()
            call = dict(version=self.version, id=self.key, status="pending")
            self.data["requests"].append(call)
            save(self.path, self.data)
            self.attempts += 1
            self.calls[self.key] += 1
            start = time.perf_counter()
            try:
                response = self.client.post(
                    f"https://generativelanguage.googleapis.com/v1beta/models/{MODEL}:generateContent",
                    json=body,
                )
                call["status"] = response.status_code
            except httpx.TransportError:
                call["status"] = "transport_error"
            call["ms"] = round((time.perf_counter() - start) * 1000, 3)
            save(self.path, self.data)
            status = call["status"]
            if status == 429:
                self.halt("HTTP 429")
            if status in (500, 502, 503, 504, "transport_error"):
                continue
            if status != 200:
                self.halt(f"HTTP {status}")
            data = response.json()
            info = data.get("usageMetadata", {})
            call["usage"] = {name: info.get(name, 0) for name in (
                "promptTokenCount", "candidatesTokenCount", "thoughtsTokenCount", "totalTokenCount"
            )}
            save(self.path, self.data)
            parts = data.get("candidates", [{}])[0].get("content", {}).get("parts", [])
            return "".join(p.get("text", "") for p in parts if not p.get("thought"))
        self.halt("request attempts exhausted")


def run(client, path=CHECKPOINT, *, versions=VERSIONS):
    if not versions or not set(versions) <= set(VERSIONS):
        raise ValueError("Unknown prompt version")
    cases = load_cases()
    digest = sha256(json.dumps(cases, sort_keys=True).encode())
    for prompt in sorted(PROMPTS.glob("qualification*.txt")):
        digest.update(prompt.read_text(encoding="utf-8").encode())
    digest.update(json.dumps(versions).encode())
    data = dict(model=MODEL, fingerprint=digest.hexdigest(), rows={v: [] for v in versions},
                requests=[], started=datetime.now(UTC).isoformat())
    if path.exists():
        prior = json.loads(path.read_text(encoding="utf-8"))
        if any(prior[k] != data[k] for k in ("model", "fingerprint")):
            raise ValueError("Model or fixtures changed. Archive the old checkpoint first.")
        data = prior
    model = Gemini(client, data, path)
    data["stop"] = None
    with TemporaryDirectory() as folder, tracing_context(enabled=False):
        engines = {v: create_db_engine(f"sqlite:///{folder}/{v}.db") for v in versions}
        try:
            sessions = {v: init_db(e) for v, e in engines.items()}
            graphs = {v: build_graph(sessions[v], model=model, prompt_version=v) for v in versions}
            for version, case in schedule(cases):
                if version not in versions:
                    continue
                key = case["id"]
                if any(r["id"] == key for r in data["rows"][version]):
                    continue
                model.begin(version, key)
                row = run_case(case, graphs[version], sessions[version], model, include_errors=True)
                if model.stop:
                    data["stop"] = model.stop
                    save(path, data)
                    print("Stopped", model.stop, version, key, flush=True)
                    break
                row["ms"] = round(row["ms"] - 1000 * model.wait, 3)
                row.pop("lead_id")
                data["rows"][version].append(row)
                save(path, data)
                print(version, key, row["action"], len(data["requests"]), flush=True)
        finally:
            for engine in engines.values():
                engine.dispose()
    return data


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--confirmed-free-tier", action="store_true", required=True)
    parser.add_argument("--v2-regression", action="store_true")
    args = parser.parse_args()
    logging.disable(logging.CRITICAL)
    config = dotenv_values(ROOT.parent / ".env")
    if config.get("GEMINI_MODEL") != MODEL or not config.get("GOOGLE_API_KEY"):
        raise SystemExit("Check free-tier model and key configuration.")
    with httpx.Client(headers={"x-goog-api-key": config["GOOGLE_API_KEY"]},
                      follow_redirects=False, timeout=45) as client:
        if args.v2_regression:
            run(client, CHECKPOINT.with_name("gemini-v2-regression.json"), versions=("v2",))
        else:
            run(client)


if __name__ == "__main__":
    main()
