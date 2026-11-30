from research_agent.models import Answer, Fact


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
        text = str(item.get("text") or "").strip()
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
