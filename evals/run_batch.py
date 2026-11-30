"""Run routing questions or the reference set and write summaries next to the traces.

expect_tools is recorded after the run. The agent never reads it.
"""

import argparse
import json
import os
from pathlib import Path

from research_agent.config import Settings
from research_agent.loop import research

ROOT = Path(__file__).resolve().parents[1]
OUTPUTS = ROOT / "evals" / "outputs"


def load_questions(path: Path) -> list[dict]:
    return json.loads(path.read_text(encoding="utf-8"))


def tool_names(result) -> list[str]:
    names = []
    for step in result.steps:
        if step.tool and step.error != "duplicate query" and step.tool not in names:
            names.append(step.tool)
    return names


def summarize(item: dict, result) -> dict:
    return {
        "id": item.get("id"),
        "question": result.question,
        "mode": result.mode,
        "expect_tools": item.get("expect_tools"),
        "tools": tool_names(result),
        "evidence_ids": [evidence.citation_id for evidence in result.evidence],
        "steps": [
            {
                "rationale": step.rationale,
                "tool": step.tool,
                "arguments": step.arguments,
                "error": step.error,
                "citation_ids": (step.output or {}).get("citation_ids", []),
            }
            for step in result.steps
        ],
        "refused": result.answer.refused,
        "error": result.error,
        "answer": result.answer.answer,
        "trace": _relative(result.trace_path),
        "elapsed_ms": result.elapsed_ms,
    }


def _relative(path: str) -> str:
    if not path:
        return path
    resolved = Path(path).resolve()
    try:
        return str(resolved.relative_to(ROOT))
    except ValueError:
        return path


def score_tools(expected, predicted) -> dict:
    exp = set(expected or [])
    pred = set(predicted or [])
    overlap = len(exp & pred)
    if not exp and not pred:
        precision = 1.0
        recall = 1.0
    else:
        precision = overlap / len(pred) if pred else 0.0
        recall = overlap / len(exp) if exp else 1.0
    return {
        "exact_match": exp == pred,
        "precision": round(precision, 3),
        "recall": round(recall, 3),
    }


def rounds(summary: dict) -> list[list[str]]:
    grouped: list[list[str]] = []
    current: list[str] = []
    last = None
    for step in summary["steps"]:
        if step["rationale"] != last:
            if current:
                grouped.append(current)
            current = []
            last = step["rationale"]
        if step["tool"]:
            current.append(step["tool"])
    if current:
        grouped.append(current)
    return grouped


def new_ids_after_first_round(summary: dict) -> list[str]:
    seen = []
    first = True
    later = []
    last = None
    for step in summary["steps"]:
        if step["rationale"] != last:
            if last is not None:
                first = False
            last = step["rationale"]
        for citation_id in step["citation_ids"]:
            if citation_id in seen:
                continue
            seen.append(citation_id)
            if not first:
                later.append(citation_id)
    return later


def run_items(items: list[dict], mode: str, max_steps: int) -> list[dict]:
    settings = Settings.from_env()
    settings.mode = mode
    settings.max_steps = max_steps
    settings.trace_dir = Path("evals/outputs")
    rows = []
    for item in items:
        print(f"running {item.get('id')} {mode}: {item['question']}", flush=True)
        result = research(item["question"], settings)
        row = summarize(item, result)
        print(f"  tools={row['tools']} refused={row['refused']} trace={row['trace']}", flush=True)
        rows.append(row)
    return rows


def write(name: str, payload) -> Path:
    OUTPUTS.mkdir(parents=True, exist_ok=True)
    path = OUTPUTS / name
    path.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    print(path, flush=True)
    return path


def read_reference_summary(path: Path) -> list[dict]:
    if not path.is_file():
        raise SystemExit(
            f"Missing {path}. Run --set reference or --set all before --set compare."
        )
    return json.loads(path.read_text(encoding="utf-8"))


def compare(reference_rows: list[dict], single_rows: list[dict]) -> list[dict]:
    single_by_id = {row["id"]: row for row in single_rows}
    missing = [row["id"] for row in reference_rows if row["id"] not in single_by_id]
    if missing:
        listed = ", ".join(str(item) for item in missing)
        raise SystemExit(f"No single-pass row for question ids: {listed}.")
    report = []
    for row in reference_rows:
        other = single_by_id[row["id"]]
        report.append(
            {
                "id": row["id"],
                "question": row["question"],
                "multi": {
                    "trace": row["trace"],
                    "tools": row["tools"],
                    "rounds": rounds(row),
                    "evidence_ids": row["evidence_ids"],
                    "answer": row.get("answer"),
                    "refused": row["refused"],
                    "error": row["error"],
                },
                "single": {
                    "trace": other["trace"],
                    "tools": other["tools"],
                    "rounds": rounds(other),
                    "evidence_ids": other["evidence_ids"],
                    "answer": other.get("answer"),
                    "refused": other["refused"],
                    "error": other["error"],
                },
                "multi_evidence_added_after_first_round": new_ids_after_first_round(row),
            }
        )
    return report


def main() -> None:
    os.chdir(ROOT)
    parser = argparse.ArgumentParser()
    parser.add_argument("--set", choices=("routing", "reference", "compare", "all"), required=True)
    parser.add_argument("--max-steps", type=int, default=4)
    args = parser.parse_args()
    if args.set in {"routing", "all"}:
        items = load_questions(ROOT / "evals" / "routing_questions.json")
        rows = run_items(items, "multi", max_steps=2)
        for row in rows:
            row.update(score_tools(row.get("expect_tools"), row["tools"]))
        exact = sum(1 for row in rows if row["exact_match"])
        write(
            "routing_summary.json",
            {
                "n": len(rows),
                "exact_matches": exact,
                "mean_precision": round(sum(row["precision"] for row in rows) / len(rows), 3),
                "mean_recall": round(sum(row["recall"] for row in rows) / len(rows), 3),
                "runs": rows,
            },
        )
    if args.set in {"reference", "all"}:
        items = load_questions(ROOT / "evals" / "questions.json")
        rows = run_items(items, "multi", args.max_steps)
        write("reference_multi_summary.json", rows)
    if args.set in {"compare", "all"}:
        reference = read_reference_summary(OUTPUTS / "reference_multi_summary.json")
        chosen = [row for row in reference if row["id"] in {4, 6}]
        items = [
            {"id": row["id"], "question": row["question"], "expect_tools": None}
            for row in load_questions(ROOT / "evals" / "questions.json")
            if row["id"] in {4, 6}
        ]
        single = run_items(items, "single", max_steps=1)
        # Preserve ids from the question file. run_items keeps them.
        single_by_question = {row["question"]: row for row in single}
        ordered = []
        missing = []
        for row in chosen:
            match = single_by_question.get(row["question"])
            if match is None:
                missing.append(row["id"])
                continue
            match["id"] = row["id"]
            ordered.append(match)
        if missing:
            listed = ", ".join(str(item) for item in missing)
            raise SystemExit(f"No single-pass row for question ids: {listed}.")
        write("comparison_q4_q6.json", compare(chosen, ordered))


if __name__ == "__main__":
    main()
