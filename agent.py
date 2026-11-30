import argparse
from pathlib import Path

from research_agent.config import Settings
from research_agent.loop import research
from research_agent.models import RunResult


def render(result: RunResult) -> str:
    answer = result.answer
    lines = [answer.answer or "(no answer)"]
    if answer.refused:
        lines.append("Status: refused")
    if answer.facts:
        lines.append("Facts:")
        for fact in answer.facts:
            lines.append(f"- {fact.text} [{', '.join(fact.citation_ids)}]")
    if answer.inferences:
        lines.append("Inferences:")
        for item in answer.inferences:
            lines.append(f"- {item}")
    if answer.unverified:
        lines.append("Unverified:")
        for fact in answer.unverified:
            lines.append(f"- {fact.text} ({fact.reason})")
    if answer.citation_ids:
        lines.append("Citations: " + ", ".join(answer.citation_ids))
    if answer.dropped_citation_ids:
        lines.append("Dropped citations: " + ", ".join(answer.dropped_citation_ids))
    if result.error:
        lines.append(f"Error: {result.error}")
    lines.append(f"Trace: {result.trace_path}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Research a question with local tools.")
    parser.add_argument("question")
    parser.add_argument("--mode", choices=("single", "multi"), default="multi")
    parser.add_argument("--max-steps", type=int)
    parser.add_argument("--trace-dir")
    args = parser.parse_args(argv)

    settings = Settings.from_env()
    settings.mode = args.mode
    if args.max_steps is not None:
        settings.max_steps = args.max_steps
    if args.trace_dir:
        settings.trace_dir = Path(args.trace_dir)

    result = research(args.question, settings)
    print(render(result))
    return 1 if result.error else 0


if __name__ == "__main__":
    raise SystemExit(main())
