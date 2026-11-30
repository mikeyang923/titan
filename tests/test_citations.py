import importlib.util

from research_agent.citations import finalize_answer, validate_answer
from research_agent.models import Evidence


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


def test_displayed_answer_uses_facts_not_unchecked_prose():
    answer = validate_answer(
        {
            "answer": "Semma is the best restaurant and the discount rate is currently 1 percent.",
            "refused": False,
            "facts": [
                {"text": "The window lends reserves.", "citation_ids": ["wiki:1"]},
                {"text": "In recent years, the discount rate has been approximately a percent.", "citation_ids": ["wiki:1"]},
            ],
            "inferences": ["This may matter.", "A second inference.", "A third inference."],
            "citation_ids": ["wiki:1"],
        },
        {"wiki:1"},
    )
    evidence = [Evidence("wiki:1", "wikipedia", "Discount window", "The window lends reserves.", "https://en.wikipedia.org/wiki/Discount_window")]
    finalize_answer(answer, evidence)
    assert answer.answer == "The window lends reserves. Inference: This may matter. A second inference."
    assert "Semma" not in answer.answer
    assert answer.unverified[0].reason == "undated time-sensitive claim"
    assert len(answer.inferences) == 2


def test_empty_facts_fall_back_to_retrieved_titles():
    evidence = [
        Evidence("arxiv:1", "arxiv", "Credit scoring paper", "abstract", "https://arxiv.org/abs/1")
    ]
    answer = validate_answer(
        {"answer": "The paper.", "refused": False, "facts": [], "inferences": [], "citation_ids": []},
        {"arxiv:1"},
    )
    finalize_answer(answer, evidence)
    assert answer.answer == "Retrieved: Credit scoring paper."
    assert answer.facts[0].citation_ids == ["arxiv:1"]


def test_fact_text_drops_wiki_list_markers():
    answer = validate_answer(
        {
            "answer": "ignored",
            "refused": False,
            "facts": [{"text": "* 4.5% Plus: * A mandatory buffer of 2.5%.", "citation_ids": ["wiki:1"]}],
            "inferences": [],
            "citation_ids": ["wiki:1"],
        },
        {"wiki:1"},
    )
    evidence = [Evidence("wiki:1", "wikipedia", "Basel III", "The 2010 standard.", "https://en.wikipedia.org/wiki/Basel_III")]
    finalize_answer(answer, evidence)
    assert "*" not in answer.answer
    assert "4.5%" in answer.answer


def test_empty_facts_use_a_result_sentence_from_the_abstract():
    evidence = [
        Evidence(
            "arxiv:1",
            "arxiv",
            "Credit scoring paper",
            "Banks use scores. On a mortgage credit risk data set, we find that predictive default probabilities are more accurate.",
            "https://arxiv.org/abs/1",
        )
    ]
    answer = validate_answer(
        {"answer": "", "refused": False, "facts": [], "inferences": [], "citation_ids": []},
        {"arxiv:1"},
    )
    finalize_answer(answer, evidence)
    assert "more accurate" in answer.answer
    assert answer.facts[0].citation_ids == ["arxiv:1"]


def test_routing_scores_report_exact_match_precision_and_recall():
    spec = importlib.util.spec_from_file_location("run_batch", "evals/run_batch.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    exact = module.score_tools(["wikipedia"], ["wikipedia"])
    extra = module.score_tools(["fred"], ["arxiv", "fred"])
    assert exact == {"exact_match": True, "precision": 1.0, "recall": 1.0}
    assert extra["exact_match"] is False
    assert extra["precision"] == 0.5
    assert extra["recall"] == 1.0
