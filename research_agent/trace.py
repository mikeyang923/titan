import os
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path

from research_agent.models import RunResult


def _display_path(path: Path) -> str:
    resolved = path.resolve()
    try:
        return str(resolved.relative_to(Path.cwd().resolve()))
    except ValueError:
        return str(path)


def write_trace(result: RunResult, directory: Path) -> str:
    directory.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    for index in range(1000):
        name = f"{stamp}.json" if index == 0 else f"{stamp}-{index}.json"
        path = directory / name
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
        except FileExistsError:
            continue
        result.trace_path = _display_path(path)
        with os.fdopen(fd, "wb") as handle:
            handle.write(_dumps(result).encode("utf-8"))
        return result.trace_path
    raise RuntimeError(f"could not write a unique trace for {stamp}")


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
