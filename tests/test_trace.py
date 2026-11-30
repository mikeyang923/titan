from datetime import datetime, timezone

from research_agent.models import Answer, RunResult
from research_agent.trace import write_trace


def _result(question: str) -> RunResult:
    return RunResult(
        question=question,
        mode="multi",
        model="scripted",
        steps=[],
        evidence=[],
        answer=Answer("answer", False, [], [], [], [], []),
        elapsed_ms=1,
        trace_path="",
    )


def test_traces_in_the_same_second_keep_both_files(tmp_path, monkeypatch):
    fixed = datetime(2026, 11, 30, 16, 0, 0, tzinfo=timezone.utc)

    class FrozenDateTime:
        @staticmethod
        def now(tz=None):
            return fixed

    monkeypatch.setattr("research_agent.trace.datetime", FrozenDateTime)
    first = write_trace(_result("first"), tmp_path)
    second = write_trace(_result("second"), tmp_path)
    first_path = tmp_path / "20261130T160000Z.json"
    second_path = tmp_path / "20261130T160000Z-1.json"
    assert first == str(first_path)
    assert second == str(second_path)
    assert '"question": "first"' in first_path.read_text(encoding="utf-8")
    assert '"question": "second"' in second_path.read_text(encoding="utf-8")
