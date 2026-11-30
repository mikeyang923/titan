import pytest

from evals.run_batch import compare, read_reference_summary


def _row(question_id: int) -> dict:
    return {
        "id": question_id,
        "question": f"q{question_id}",
        "trace": "trace.json",
        "tools": ["wikipedia"],
        "steps": [{"rationale": "why", "tool": "wikipedia", "citation_ids": ["wiki:1"]}],
        "evidence_ids": ["wiki:1"],
        "refused": False,
        "error": None,
    }


def test_read_reference_summary_requires_the_file(tmp_path):
    path = tmp_path / "reference_multi_summary.json"
    with pytest.raises(SystemExit, match="--set reference or --set all"):
        read_reference_summary(path)


def test_compare_names_missing_question_ids():
    with pytest.raises(SystemExit, match="question ids: 4"):
        compare([_row(4)], [_row(6)])


def test_compare_pairs_rows_with_the_same_id():
    report = compare([_row(4)], [_row(4)])
    assert report[0]["id"] == 4
    assert report[0]["single"]["tools"] == ["wikipedia"]
    assert report[0]["multi"]["evidence_ids"] == ["wiki:1"]
