import json
import re
import time

from research_agent.citations import finalize_answer, validate_answer
from research_agent.config import Settings
from research_agent.http import HttpClient
from research_agent.llm import OllamaLLM
from research_agent.models import Answer, Evidence, RunResult, StepRecord
from research_agent.tools import build_registry
from research_agent.trace import write_trace

PLAN_SCHEMA = {
    "type": "object",
    "properties": {
        "why": {
            "type": "string",
            "description": "Two sentences explaining why these tools and queries were chosen.",
        },
        "missing": {
            "type": "string",
            "description": "What the question still needs after this round. Empty if nothing is missing.",
        },
        "action": {"type": "string", "enum": ["tool", "finish"]},
        "calls": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "tool": {"type": "string"},
                    "query": {"type": "string"},
                },
                "required": ["tool", "query"],
            },
        },
    },
    "required": ["why", "missing", "action", "calls"],
}

SYNTH_INSTRUCTIONS = (
    "Answer only from the evidence. "
    "Each fact must be stated by the evidence item whose citation id you attach. "
    "A shared keyword is not enough. If that item does not say the claim, omit the fact. "
    "A rate, price, or other time-sensitive figure may be called current only when the cited evidence gives its date or period. "
    "If the evidence is undated, either omit the figure or say that the source does not date it. "
    "When the source says \"recent years\" or \"currently\" without a calendar year, say that the source gives no calendar year. "
    "inferences are your reasoning. Do not repeat a fact as an inference, and do not put a missing citation there. "
    "A request for the best restaurant, movie, product, or other consumer recommendation is out of scope even if a page exists. "
    "Do not name a winner. Set refused to true for those questions and for anything else outside Wikipedia, arXiv, and US economic data. "
    "If the evidence answers an in-scope question, set refused to false. "
    "Write at most 5 facts and 2 inferences. Do not contradict a fact you cite. "
    "The displayed answer is built only from facts and inferences. "
    "For a paper, each fact is one result sentence from the abstract, not the title."
)

SYNTH_SCHEMA = {
    "type": "object",
    "properties": {
        "answer": {"type": "string"},
        "refused": {"type": "boolean"},
        "facts": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "text": {"type": "string"},
                    "citation_ids": {"type": "array", "items": {"type": "string"}},
                },
                "required": ["text", "citation_ids"],
            },
        },
        "inferences": {"type": "array", "items": {"type": "string"}},
        "citation_ids": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["answer", "refused", "facts", "inferences", "citation_ids"],
}

EMPTY_ANSWER = Answer("", False, [], [], [], [], [])
_CONSUMER = re.compile(
    r"\b(?:best|which|recommend\w*)\b(?:\W+\w+){0,6}\W+\b(?:restaurant|movie|film|product|smartphone|hotel)\b",
    re.IGNORECASE,
)


def consumer_recommendation(question: str) -> bool:
    return _CONSUMER.search(question) is not None


def research(
    question: str,
    settings: Settings,
    *,
    llm=None,
    registry=None,
    trace_dir=None,
) -> RunResult:
    started = time.monotonic()
    if registry is None:
        tool_http = HttpClient(settings.user_agent, settings.tool_timeout, settings.retries)
        registry = build_registry(settings, tool_http)
    if llm is None:
        llm_http = HttpClient(settings.user_agent, settings.llm_timeout, retries=1)
        llm = OllamaLLM(settings.ollama_host, settings.model, llm_http)

    if consumer_recommendation(question):
        result = RunResult(
            question=question,
            mode=settings.mode,
            model=settings.model,
            steps=[
                StepRecord(
                    "The question asks for a consumer recommendation, so none of the research tools apply. Still missing: nothing these tools should answer.",
                    None,
                    None,
                    None,
                    None,
                )
            ],
            evidence=[],
            answer=Answer(
                "This asks for a consumer recommendation. These sources are not used to pick a winner.",
                True,
                [],
                [],
                [],
                [],
                [],
            ),
            elapsed_ms=int((time.monotonic() - started) * 1000),
            trace_path="",
        )
        result.trace_path = write_trace(result, trace_dir or settings.trace_dir)
        return result

    evidence: list[Evidence] = []
    steps: list[StepRecord] = []
    seen: set[str] = set()
    seen_ids: set[str] = set()
    error = None
    rounds = 1 if settings.mode == "single" else settings.max_steps

    for _ in range(rounds):
        messages = _plan_messages(question, registry, evidence, steps)
        try:
            plan = llm.complete_json(messages, PLAN_SCHEMA)
        except Exception as exc:
            error = f"planner failed: {exc}"
            break
        why, missing, action, calls = _normalize_plan(plan)
        if _rationale_too_short(why):
            try:
                plan = llm.complete_json(
                    messages
                    + [
                        {"role": "assistant", "content": json.dumps(plan)},
                        {
                            "role": "user",
                            "content": (
                                "why must be two sentences explaining why each tool and query was chosen. "
                                "missing must say what is still unanswered. Do not reply with only the query."
                            ),
                        },
                    ],
                    PLAN_SCHEMA,
                )
            except Exception as exc:
                error = f"planner failed: {exc}"
                break
            why, missing, action, calls = _normalize_plan(plan)
        if (action == "finish" or not calls) and not evidence:
            try:
                plan = llm.complete_json(
                    messages
                    + [
                        {"role": "assistant", "content": json.dumps(plan)},
                        {
                            "role": "user",
                            "content": (
                                "No evidence has been retrieved. Naming a tool in why does not run it. "
                                "Set action to \"tool\" and put the call in calls, unless the question is outside "
                                "Wikipedia, arXiv, and US economic data."
                            ),
                        },
                    ],
                    PLAN_SCHEMA,
                )
            except Exception as exc:
                error = f"planner failed: {exc}"
                break
            why, missing, action, calls = _normalize_plan(plan)
        rationale = why if not missing else f"{why} Still missing: {missing}"
        if action == "finish" or not calls:
            steps.append(StepRecord(rationale, None, None, None, None))
            break
        added = 0
        for name, query in calls[: settings.max_calls]:
            if name == "arxiv" and re.search(r"\brecent\b", question, re.IGNORECASE):
                if "recent" not in query.lower():
                    query = f"{query} recent"
            key = _dedup_key(name, query)
            if key in seen:
                steps.append(StepRecord(rationale, name, {"query": query}, None, "duplicate query"))
                continue
            seen.add(key)
            result = registry.run(name, query)
            steps.append(StepRecord(rationale, name, {"query": query}, result.raw, result.error))
            for item in result.evidence:
                if item.citation_id in seen_ids:
                    for existing in evidence:
                        if existing.citation_id != item.citation_id:
                            continue
                        if item.text.count("%") > existing.text.count("%") or (
                            len(item.text) > len(existing.text) and item.text.count("%") >= existing.text.count("%")
                        ):
                            existing.text = item.text
                            added += 1
                    continue
                seen_ids.add(item.citation_id)
                evidence.append(item)
                added += 1
        if added == 0 and evidence:
            break

    answer = EMPTY_ANSWER
    if error is None:
        try:
            payload = _synthesize(llm, question, evidence)
            answer = finalize_answer(
                validate_answer(payload, {item.citation_id for item in evidence}),
                evidence,
            )
            if _answer_too_thin(answer):
                payload = llm.complete_json(
                    _synth_messages(question, evidence)
                    + [
                        {
                            "role": "user",
                            "content": (
                                "Each fact must be a complete sentence supported by its citation. "
                                "Do not answer with only a title or the words 'the paper'."
                            ),
                        }
                    ],
                    SYNTH_SCHEMA,
                )
                answer = finalize_answer(
                    validate_answer(payload, {item.citation_id for item in evidence}),
                    evidence,
                )
        except Exception as exc:
            error = f"synthesis failed: {exc}"

    result = RunResult(
        question=question,
        mode=settings.mode,
        model=settings.model,
        steps=steps,
        evidence=evidence,
        answer=answer,
        elapsed_ms=int((time.monotonic() - started) * 1000),
        trace_path="",
        error=error,
    )
    result.trace_path = write_trace(result, trace_dir or settings.trace_dir)
    return result


def _plan_messages(question, registry, evidence, steps) -> list[dict]:
    prior = [
        f"{step.tool}: {step.arguments.get('query')}"
        for step in steps
        if step.tool and step.arguments
    ]
    return [
        {
            "role": "system",
            "content": (
                "You plan research using only the tools listed below. "
                "Request only the tools the question needs. "
                "Wikipedia for institutions, definitions, and history. "
                "arXiv only when the question asks for papers or research. "
                "FRED only for a measured US economic series. "
                "Use two tools only when the question asks for two of those kinds of evidence. "
                "If the question says recent papers, include the word recent in the arXiv query and do not add a year range. "
                "why must be two sentences: why these tools and queries, and why the others are unnecessary. "
                "missing names one subtopic the evidence does not yet answer, in a few words. "
                "The next query must use that subtopic and must not repeat a previous query. "
                "missing is empty only when every part of the question is already answered. "
                "Do not finish while Evidence is None. "
                "Set action to \"tool\" and list the calls; naming a tool only in why does not run it. "
                "Use action \"finish\" and an empty calls list only after evidence is sufficient, "
                "or when the question is outside Wikipedia, arXiv, and US economic data. "
                "A request for the best restaurant, movie, product, or other consumer recommendation is out of scope even if a page exists. Do not name a winner. "
                "Do not repeat a previous query.\n"
                f"{registry.catalog()}"
            ),
        },
        {
            "role": "user",
            "content": (
                f"Question: {question}\n\n"
                f"Previous queries:\n{chr(10).join(prior) or 'None'}\n\n"
                f"Prior results:\n{_prior_results(steps)}\n\n"
                f"Evidence:\n{_evidence_text(evidence)}"
            ),
        },
    ]


def _synthesize(llm, question: str, evidence: list[Evidence]) -> dict:
    try:
        return llm.complete_json(_synth_messages(question, evidence), SYNTH_SCHEMA)
    except Exception as exc:
        if "timed out" not in str(exc).lower() or not evidence:
            raise
        return llm.complete_json(_synth_messages(question, evidence[:6], limit=700), SYNTH_SCHEMA)


def _synth_messages(question, evidence, limit: int = 1500) -> list[dict]:
    return [
        {
            "role": "system",
            "content": SYNTH_INSTRUCTIONS,
        },
        {
            "role": "user",
            "content": f"Question: {question}\n\nEvidence:\n{_evidence_text(evidence, limit)}",
        },
    ]


def _evidence_text(evidence: list[Evidence], limit: int = 1500) -> str:
    if not evidence:
        return "None"
    blocks = [f"[{item.citation_id}] {item.title}\n{item.text[:limit]}" for item in evidence]
    return "\n\n".join(blocks)


def _prior_results(steps: list[StepRecord]) -> str:
    lines = []
    for step in steps:
        if not step.tool:
            continue
        output = step.output or {}
        note = output.get("summary") or output.get("note") or ""
        ids = output.get("citation_ids") or []
        query = (step.arguments or {}).get("query", "")
        error = f" Error: {step.error}." if step.error else ""
        lines.append(f"{step.tool} query={query} citations={ids or 'none'} {note}{error}".strip())
    return "\n".join(lines) or "None"


def _answer_too_thin(answer: Answer) -> bool:
    return not answer.refused and len(answer.answer.split()) < 6


def _rationale_too_short(why: str) -> bool:
    return len(why.split()) < 6


def _normalize_plan(payload: dict) -> tuple[str, str, str, list[tuple[str, str]]]:
    why = str(payload.get("why") or payload.get("thought") or "").strip()
    missing = str(payload.get("missing") or "").strip()
    action = str(payload.get("action") or "finish")
    if action not in {"tool", "finish"}:
        action = "finish"
    calls = []
    for call in payload.get("calls") or []:
        if not isinstance(call, dict):
            continue
        name = str(call.get("tool") or "").strip()
        query = str(call.get("query") or "").strip()
        if name and query:
            calls.append((name, query))
    return why, missing, action, calls


def _dedup_key(name: str, query: str) -> str:
    return f"{name.casefold()}::{' '.join(query.split()).casefold()}"
