from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

from research_agent.models import RunResult


def write_trace(result: RunResult, directory: Path) -> str:
    directory.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    path = directory / f"{stamp}.json"
    path.write_text(_dumps(result), encoding="utf-8")
    return str(path)


def _dumps(result: RunResult) -> str:
    import json

    payload = {
        "question": result.question,
        "mode": result.mode,
        "model": result.model,
        "elapsed_ms": result.elapsed_ms,
        "error": result.error,
        "steps": [asdict(step) for step in result.steps],
        "evidence": [item.as_dict() for item in result.evidence],
        "answer": {
            "answer": result.answer.answer,
            "refused": result.answer.refused,
            "facts": [asdict(fact) for fact in result.answer.facts],
            "inferences": result.answer.inferences,
            "unverified": [asdict(fact) for fact in result.answer.unverified],
            "citation_ids": result.answer.citation_ids,
            "dropped_citation_ids": result.answer.dropped_citation_ids,
        },
    }
    return json.dumps(payload, indent=2)
