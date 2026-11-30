import re

from research_agent.models import Answer, Evidence, Fact

MAX_FACTS = 5
MAX_INFERENCES = 2
_YEAR = re.compile(r"\b(?:19|20)\d{2}\b")
_SENSITIVE = re.compile(
    r"recent years|currently|\bcurrent\b|approximately|\d+(?:\.\d+)?\s*(?:%|percent)",
    re.IGNORECASE,
)


def resolve_id(citation_id: str, known_ids: set[str]) -> str | None:
    """Accept a bare id only when exactly one retrieved id uses it after the colon."""
    if citation_id in known_ids:
        return citation_id
    matches = [item for item in known_ids if item.split(":", 1)[-1] == citation_id]
    if len(matches) == 1:
        return matches[0]
    return None


def validate_answer(payload: dict, known_ids: set[str]) -> Answer:
    """Keep cited facts. Invalid citations are unverified, not inferences."""
    facts: list[Fact] = []
    unverified: list[Fact] = []
    for item in payload.get("facts") or []:
        if not isinstance(item, dict):
            continue
        text = _clean_fact(str(item.get("text") or ""))
        if not text:
            continue
        raw_ids = [str(value) for value in item.get("citation_ids") or []]
        resolved = []
        missing = []
        for value in raw_ids:
            match = resolve_id(value, known_ids)
            if match is None:
                missing.append(value)
            else:
                resolved.append(match)
        if raw_ids and not missing:
            facts.append(Fact(text, resolved))
            continue
        if not raw_ids:
            reason = "no citation id"
        else:
            reason = "unknown citation id: " + ", ".join(missing)
        unverified.append(Fact(text, raw_ids, reason))

    requested = [str(value) for value in payload.get("citation_ids") or []]
    inferences = [
        text
        for text in (str(item).strip() for item in payload.get("inferences") or [])
        if text
    ]
    return Answer(
        answer=str(payload.get("answer") or "").strip(),
        refused=bool(payload.get("refused")),
        facts=facts,
        inferences=inferences,
        citation_ids=[match for value in requested if (match := resolve_id(value, known_ids))],
        unverified=unverified,
        dropped_citation_ids=[value for value in requested if resolve_id(value, known_ids) is None],
    )


def finalize_answer(answer: Answer, evidence: list[Evidence]) -> Answer:
    """The displayed answer is only validated facts and inferences."""
    by_id = {item.citation_id: item.text for item in evidence}
    kept: list[Fact] = []
    for fact in answer.facts:
        cited = " ".join(by_id.get(citation_id, "") for citation_id in fact.citation_ids)
        if _SENSITIVE.search(fact.text) and not _YEAR.search(fact.text) and not _YEAR.search(cited):
            fact.reason = "undated time-sensitive claim"
            answer.unverified.append(fact)
            continue
        kept.append(fact)
    answer.facts = kept[:MAX_FACTS]
    for fact in kept[MAX_FACTS:]:
        fact.reason = "omitted to keep the answer short"
        answer.unverified.append(fact)
    answer.inferences = answer.inferences[:MAX_INFERENCES]
    if not answer.refused and not kept[:MAX_FACTS] and evidence:
        answer.facts = []
        for item in evidence:
            sentence = _support_sentence(item.text)
            if not sentence:
                continue
            answer.facts.append(Fact(sentence, [item.citation_id]))
            if len(answer.facts) == MAX_FACTS:
                break
        if not answer.facts:
            answer.facts = [
                Fact(f"Retrieved: {item.title}.", [item.citation_id]) for item in evidence[:MAX_FACTS]
            ]
        answer.unverified.append(
            Fact("No sentence from the evidence was kept.", [], "no supported sentence")
        )
    answer.citation_ids = []
    for fact in answer.facts:
        for citation_id in fact.citation_ids:
            if citation_id not in answer.citation_ids:
                answer.citation_ids.append(citation_id)
    if not answer.refused:
        answer.answer = _compose(answer)
    elif not answer.answer:
        answer.answer = "This question is outside Wikipedia, arXiv, and US economic data."
    return answer


def _clean_fact(text: str) -> str:
    return " ".join(re.sub(r"(^|\s)\*+\s*", r"\1", text).split())


def _support_sentence(text: str) -> str:
    flat = " ".join(text.split())
    parts = re.split(r"(?<=[.!?])\s+", flat)
    marker = re.compile(
        r"\b(we find|we show|results|outperform|improv|accurac|requires|minimum)\b|\d+(?:\.\d+)?%",
        re.IGNORECASE,
    )
    for part in parts:
        if len(part) >= 40 and marker.search(part):
            return part.strip()[:420]
    return ""


def _compose(answer: Answer) -> str:
    sentences = [fact.text.rstrip(".") + "." for fact in answer.facts]
    text = " ".join(sentences)
    if answer.inferences:
        inferred = " ".join(item.rstrip(".") + "." for item in answer.inferences)
        text = f"{text} Inference: {inferred}".strip()
    return text or "(no supported answer)"
