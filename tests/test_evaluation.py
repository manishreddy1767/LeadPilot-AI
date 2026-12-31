import json
import socket

from evaluation.run import evaluate, load_cases, metrics, save


def test_labels_and_scripts():
    cases = load_cases()
    assert [c["id"] for c in cases] == list(range(1, 51))
    assert len({c["message"] for c in cases}) == 50
    assert sum(c["gold"] != c["scripted"] for c in cases) == 6
    for case in cases:
        assert all(value in case["message"] for value in case["gold"].values())


def test_unscored_counts_as_miss():
    row = dict(label="Hot", prediction=None, action="blocked", expected="consultation",
               slots=1, populated=1, matched=0, wrong_fields=["need"], ms=1)
    result = metrics([row])
    assert result["matrix"]["Hot"]["Unscored"] == 1
    assert result["hot_recall"] == result["extraction"] == result["routing"] == 0
    assert result["classes"]["Hot"]["precision"] is None


def test_paired_evaluation_offline(tmp_path, monkeypatch):
    def offline(*args, **kwargs):
        raise AssertionError("Unexpected external call")

    monkeypatch.setattr(socket.socket, "connect", offline)
    monkeypatch.setattr("src.agents.qualification.gemini", offline)
    report = evaluate()
    save(report, tmp_path)
    assert json.loads((tmp_path / "simulated.json").read_text()) == report
    assert "Simulated" in (tmp_path / "simulated.md").read_text()
    a, b = report["variants"].values()
    assert a["summary"]["tokens"]["input"] > b["summary"]["tokens"]["input"]
    assert a["summary"]["matrix"] == b["summary"]["matrix"]
    assert a["failures"] == b["failures"]
    for run in (a, b):
        s = run["summary"]
        assert len(run["cases"]) == 50
        assert sum(sum(row.values()) for row in s["matrix"].values()) == 40
        assert s["hot_recall"] == round(s["matrix"]["Hot"]["Hot"] / 15, 5)
        assert s["slots"] == 320 and s["populated"] == 115
        assert s["calls"] == 41 and s["unique_leads"] == 49
        assert all(s["identity_checks"].values())
        assert s["deduplication"] == 1
        assert run["cases"][3]["calls"] == 2
        assert all(row["calls"] == 0 for row in run["cases"][40:])
