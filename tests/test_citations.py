from research_agent.citations import validate_answer


def test_bare_page_id_maps_when_only_one_evidence_id_matches():
    answer = validate_answer(
        {
            "answer": "The window lends reserves.",
            "refused": False,
            "facts": [{"text": "The window lends reserves.", "citation_ids": ["1646027"]}],
            "inferences": [],
            "citation_ids": ["1646027"],
        },
        {"wiki:1646027"},
    )
    assert answer.facts[0].citation_ids == ["wiki:1646027"]
    assert answer.citation_ids == ["wiki:1646027"]
    assert answer.unverified == []


def test_ambiguous_bare_id_stays_unverified():
    answer = validate_answer(
        {
            "answer": "x",
            "refused": False,
            "facts": [{"text": "x", "citation_ids": ["1"]}],
            "inferences": ["kept"],
            "citation_ids": ["1"],
        },
        {"wiki:1", "arxiv:1"},
    )
    assert answer.facts == []
    assert answer.inferences == ["kept"]
    assert answer.unverified[0].reason.startswith("unknown citation id")
