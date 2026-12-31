"""Exercise quota and reporting behavior without network access."""
import json
from types import SimpleNamespace
from unittest.mock import Mock

import httpx
import pytest

from evaluation import live, live_report
from src.models.qualification import Extraction


@pytest.fixture
def clock(monkeypatch):
    now = [1000.0]

    def sleep(seconds):
        now[0] += seconds

    fake = SimpleNamespace(time=lambda: now[0], perf_counter=lambda: now[0], sleep=sleep)
    monkeypatch.setattr(live, "time", fake)
    return fake


def success():
    facts = {**dict.fromkeys(Extraction.model_fields), "need": "CRM demo"}
    return httpx.Response(200, json={
        "candidates": [{"content": {"parts": [{"text": json.dumps(facts)}]}}],
        "usageMetadata": {"promptTokenCount": 100, "candidatesTokenCount": 45,
                          "thoughtsTokenCount": 5, "totalTokenCount": 150},
    })


def test_schedule_balanced():
    pairs = [(v, c["id"]) for v, c in live.schedule(live.load_cases())]
    assert len(pairs) == len(set(pairs)) == 100
    assert pairs[20:26] == [("v1", 1), ("v2", 1), ("v2", 16),
                            ("v1", 16), ("v1", 31), ("v2", 31)]


def test_rate_stop_checkpoint_resume_and_report(clock, tmp_path):
    client = Mock()
    path = tmp_path / "state.json"
    client.post.side_effect = [success(), httpx.Response(429, text="private error")]
    first = live.run(client, path)
    assert first["stop"] == "HTTP 429" and client.post.call_count == 2
    assert "private error" not in path.read_text()
    assert len(first["rows"]["v1"]) == 11 and len(first["rows"]["v2"]) == 10
    report = live_report.report(first)
    assert report["variants"]["v1"]["summary"]["labeled"] == 1
    assert report["variants"]["v1"]["paired"]["labeled"] == 0
    assert report["variants"]["v2"]["incomplete"] == list(range(1, 41))
    assert "n/a" in live_report.render(report)
    client.post.side_effect = [success(), httpx.Response(429)]
    second = live.run(client, path)
    assert client.post.call_count == 4
    assert second["requests"][2]["version"] == "v2"
    assert second["requests"][2]["id"] == 1
    assert second["requests"][3]["id"] == 16
    assert second["last_start"] >= 1036
    live_report.write(second, tmp_path)
    saved = json.loads((tmp_path / "live.json").read_text())
    assert saved["usage"]["tokens"]["totalTokenCount"] == 300
    assert saved["usage"]["http_429"] == 2
    assert saved["variants"]["v2"]["paired"]["accuracy"] == 0
    assert not (tmp_path / "simulated.json").exists()


def test_rate_and_attempt_bound(clock, tmp_path):
    starts = []

    def busy(*args, **kwargs):
        starts.append(clock.time())
        return httpx.Response(503)

    client = Mock()
    client.post.side_effect = busy
    data = live.run(client, tmp_path / "state.json")
    assert data["stop"] == "request attempts exhausted"
    assert len(starts) == 3
    assert all(b - a >= 12 for a, b in zip(starts, starts[1:]))


def test_no_retry_on_credential_failure(clock, tmp_path):
    client = Mock()
    client.post.return_value = httpx.Response(403)
    data = live.run(client, tmp_path / "state.json")
    assert client.post.call_count == 1 and data["stop"] == "HTTP 403"
    assert live_report.report(data)["usage"]["successful"] == 0


def test_malformed_repair_respects_global_pacing(clock, tmp_path):
    client = Mock()
    invalid = httpx.Response(200, json={"candidates": [{"content": {"parts": [{"text": "bad"}]}}]})
    client.post.side_effect = [invalid, success(), httpx.Response(429)]
    data = live.run(client, tmp_path / "state.json")
    assert data["rows"]["v1"][-1]["calls"] == 2
    assert data["last_start"] >= 1024
    assert data["stop"] == "HTTP 429"
    assert "failed validation" in client.post.call_args_list[1].kwargs["json"]["systemInstruction"]["parts"][0]["text"]


def test_live_schedule_isolated_from_scripts(clock, tmp_path):
    """Exercise all IDs with fake transport and a virtual clock."""
    client = Mock()
    starts = []

    def respond(url, *, json):
        starts.append(clock.time())
        assert set(json) == {"contents", "systemInstruction", "generationConfig"}
        assert "scripted" not in str(json) and "example.invalid" not in str(json)
        return success()

    client.post.side_effect = respond
    state = tmp_path / "checkpoint.json"
    data = live.run(client, state)
    assert len(starts) == 80
    assert all(b-a >= 60 for a, b in zip(starts, starts[5:]))
    assert all(b-a >= 12 for a, b in zip(starts, starts[1:]))
    result = live_report.report(data)
    assert result["paired_ids"] == list(range(1, 51))
    for variant in result["variants"].values():
        assert not variant["incomplete"]
        assert variant["summary"]["bypassed"] == 10
        assert variant["summary"]["slots"] == 320
    live.run(client, state)
    assert client.post.call_count == 80
    data["fingerprint"] = "changed"
    live.save(state, data)
    with pytest.raises(ValueError, match="fixtures changed"):
        live.run(client, state)
    assert client.post.call_count == 80


def test_single_variant_has_separate_release_gate(clock, tmp_path):
    from evaluation.regression import assess, render
    from evaluation.run import ROOT

    client = Mock()
    client.post.return_value = success()
    data = live.run(client, tmp_path / "candidate.json", versions=("v2",))
    baseline = json.loads((ROOT / "reports/live.json").read_text(encoding="utf-8"))
    assert set(data["rows"]) == {"v2"} and client.post.call_count == 40
    report = assess(data, baseline)
    assert report["checks"]["complete"]
    assert not report["checks"]["hot_recall_preserved"]
    assert not report["passed"]
    assert "FAIL" in render(report)
    data["rows"]["v2"].pop()
    assert not assess(data, baseline)["checks"]["complete"]
