import json

from agent import render
from research_agent.config import Settings
from research_agent.loop import research
from research_agent.models import Evidence, ToolResult
from research_agent.tools.registry import Registry


class ScriptedLLM:
    def __init__(self, payloads):
        self.payloads = list(payloads)
        self.calls = 0

    def complete_json(self, messages, schema):
        self.calls += 1
        return self.payloads.pop(0)


class StubTool:
    def __init__(self, name, citation_id):
        self.name = name
        self.description = name
        self.citation_id = citation_id
        self.queries = []

    def run(self, query):
        self.queries.append(query)
        evidence = Evidence(self.citation_id, self.name, query, f"body {query}", "http://example")
        return ToolResult([evidence], {"query": query, "text": evidence.text})


def _settings(mode, max_steps=4):
    return Settings(mode=mode, max_steps=max_steps, model="scripted")


def _plan(why, action, calls, missing="A dated comparison is still missing."):
    return {"why": why, "missing": missing, "action": action, "calls": calls}


SYNTH = {
    "answer": "Supported answer.",
    "refused": False,
    "facts": [
        {"text": "From the page.", "citation_ids": ["wiki:1"]},
        {"text": "Made up.", "citation_ids": ["wiki:missing"]},
        {"text": "No source.", "citation_ids": []},
    ],
    "inferences": ["This may matter later."],
    "citation_ids": ["wiki:1", "wiki:missing"],
}


def test_single_pass_runs_every_call_in_one_round(tmp_path):
    wiki = StubTool("wikipedia", "wiki:1")
    arxiv = StubTool("arxiv", "arxiv:1")
    llm = ScriptedLLM(
        [
            _plan(
                "Wikipedia defines the facility and arXiv may have papers, so both are requested together.",
                "tool",
                [
                    {"tool": "wikipedia", "query": "discount window"},
                    {"tool": "arxiv", "query": "discount window"},
                ],
            ),
            SYNTH,
        ]
    )
    result = research(
        "question",
        _settings("single", max_steps=4),
        llm=llm,
        registry=Registry([wiki, arxiv]),
        trace_dir=tmp_path,
    )
    assert wiki.queries == ["discount window"]
    assert arxiv.queries == ["discount window"]
    assert llm.calls == 2
    assert result.answer.facts[0].citation_ids == ["wiki:1"]
    assert [item.text for item in result.answer.unverified] == ["Made up.", "No source."]
    assert result.answer.inferences == ["This may matter later."]
    assert result.answer.dropped_citation_ids == ["wiki:missing"]
    trace = json.loads((tmp_path / next(tmp_path.iterdir())).read_text())
    assert trace["mode"] == "single"
    assert trace["steps"][0]["arguments"] == {"query": "discount window"}
    assert trace["answer"]["unverified"][0]["reason"].startswith("unknown citation")


def test_multi_stops_at_max_steps(tmp_path):
    wiki = StubTool("wikipedia", "wiki:1")
    llm = ScriptedLLM(
        [
            _plan("The first search has to establish the basic definition before anything else.", "tool", [{"tool": "wikipedia", "query": "one"}]),
            _plan("The definition is in hand, and a second query is still needed for the remaining gap.", "tool", [{"tool": "wikipedia", "query": "two"}]),
            SYNTH,
        ]
    )
    result = research(
        "question",
        _settings("multi", max_steps=2),
        llm=llm,
        registry=Registry([wiki]),
        trace_dir=tmp_path,
    )
    assert wiki.queries == ["one", "two"]
    assert llm.calls == 3
    assert result.error is None


def test_duplicate_query_is_not_executed_again(tmp_path):
    wiki = StubTool("wikipedia", "wiki:1")
    llm = ScriptedLLM(
        [
            _plan(
                "One Wikipedia query covers Basel III, and the second call is the same search.",
                "tool",
                [
                    {"tool": "wikipedia", "query": "Basel III"},
                    {"tool": "wikipedia", "query": "  basel   iii "},
                ],
            ),
            SYNTH,
        ]
    )
    result = research(
        "question",
        _settings("single"),
        llm=llm,
        registry=Registry([wiki]),
        trace_dir=tmp_path,
    )
    assert wiki.queries == ["Basel III"]
    assert result.steps[1].error == "duplicate query"


def test_duplicate_evidence_is_kept_once_and_a_barren_round_stops(tmp_path):
    class SamePage:
        name = "wikipedia"
        description = "wikipedia"

        def __init__(self):
            self.queries = []

        def run(self, query):
            self.queries.append(query)
            evidence = Evidence("wiki:1", "wikipedia", "Discount window", "body", "https://example.test/window")
            return ToolResult([evidence], {"query": query, "citation_ids": ["wiki:1"]})

    wiki = SamePage()
    llm = ScriptedLLM(
        [
            _plan(
                "Wikipedia is the only source this definition needs, so the other tools stay unused.",
                "tool",
                [{"tool": "wikipedia", "query": "first"}],
            ),
            _plan(
                "The same page is already in hand, so another search would not add a source.",
                "tool",
                [{"tool": "wikipedia", "query": "second"}],
            ),
            SYNTH,
            _plan(
                "This third plan must not run because the previous round added no evidence.",
                "tool",
                [{"tool": "wikipedia", "query": "third"}],
            ),
        ]
    )
    result = research(
        "question",
        _settings("multi", max_steps=4),
        llm=llm,
        registry=Registry([wiki]),
        trace_dir=tmp_path,
    )
    assert wiki.queries == ["first", "second"]
    assert [item.citation_id for item in result.evidence] == ["wiki:1"]
    assert llm.calls == 3
    rendered = render(result)
    assert "Discount window: https://example.test/window" in rendered
    assert "Semma" not in rendered


def test_thin_answer_is_rewritten_from_the_evidence(tmp_path):
    wiki = StubTool("wikipedia", "wiki:1")
    llm = ScriptedLLM(
        [
            _plan(
                "Wikipedia is enough for this definition, so arXiv and FRED are not called.",
                "tool",
                [{"tool": "wikipedia", "query": "discount window"}],
                missing="",
            ),
            {
                "answer": "The paper.",
                "refused": False,
                "facts": [{"text": "The paper.", "citation_ids": ["wiki:1"]}],
                "inferences": [],
                "citation_ids": ["wiki:1"],
            },
            {
                "answer": "ignored prose",
                "refused": False,
                "facts": [
                    {
                        "text": "The discount window lends reserves to eligible institutions.",
                        "citation_ids": ["wiki:1"],
                    }
                ],
                "inferences": [],
                "citation_ids": ["wiki:1"],
            },
        ]
    )
    result = research(
        "question",
        _settings("single"),
        llm=llm,
        registry=Registry([wiki]),
        trace_dir=tmp_path,
    )
    assert result.answer.answer == "The discount window lends reserves to eligible institutions."


def test_finish_without_evidence_is_sent_back_to_call_a_tool(tmp_path):
    wiki = StubTool("wikipedia", "wiki:1")
    llm = ScriptedLLM(
        [
            _plan(
                "Wikipedia covers this institution, and arXiv and FRED are unnecessary for a definition.",
                "finish",
                [],
                missing="",
            ),
            _plan(
                "No evidence exists yet, so Wikipedia has to run before any answer is written.",
                "tool",
                [{"tool": "wikipedia", "query": "discount window"}],
                missing="",
            ),
            SYNTH,
        ]
    )
    result = research(
        "What is the discount window?",
        _settings("single"),
        llm=llm,
        registry=Registry([wiki]),
        trace_dir=tmp_path,
    )
    assert wiki.queries == ["discount window"]
    assert result.answer.refused is False


def test_restaurant_question_refuses_without_tools(tmp_path):
    wiki = StubTool("wikipedia", "wiki:1")
    result = research(
        "What is the best restaurant in New York City?",
        _settings("multi"),
        llm=ScriptedLLM([]),
        registry=Registry([wiki]),
        trace_dir=tmp_path,
    )
    assert result.answer.refused is True
    assert wiki.queries == []
    assert "winner" in result.answer.answer
    assert "consumer recommendation" in result.steps[0].rationale


def test_finish_without_tools_refuses(tmp_path):
    llm = ScriptedLLM(
        [
            _plan(
                "Restaurant choice is outside Wikipedia, arXiv, and US economic data, so no tool applies.",
                "finish",
                [],
                missing="",
            ),
            {
                "answer": "I cannot rank restaurants from these sources.",
                "refused": True,
                "facts": [],
                "inferences": [],
                "citation_ids": [],
            },
        ]
    )
    result = research(
        "best restaurant",
        _settings("multi"),
        llm=llm,
        registry=Registry([StubTool("wikipedia", "wiki:1")]),
        trace_dir=tmp_path,
    )
    assert result.answer.refused is True
    assert result.evidence == []
    assert result.steps[0].tool is None


def test_unknown_tool_is_recorded_and_synthesis_still_runs(tmp_path):
    wiki = StubTool("wikipedia", "wiki:1")
    llm = ScriptedLLM(
        [
            _plan(
                "The unknown tool may fail, so Wikipedia is included in the same round as a fallback.",
                "tool",
                [
                    {"tool": "missing", "query": "x"},
                    {"tool": "wikipedia", "query": "y"},
                ],
            ),
            SYNTH,
        ]
    )
    result = research(
        "question",
        _settings("single"),
        llm=llm,
        registry=Registry([wiki]),
        trace_dir=tmp_path,
    )
    assert result.steps[0].error == "unknown tool: missing"
    assert wiki.queries == ["y"]
    assert result.error is None


def test_short_rationale_is_retried_before_tools_run(tmp_path):
    wiki = StubTool("wikipedia", "wiki:1")
    llm = ScriptedLLM(
        [
            _plan("discount window", "tool", [{"tool": "wikipedia", "query": "too broad"}], missing=""),
            _plan(
                "Wikipedia is the source for how the discount window works. A dated rate is still missing.",
                "tool",
                [{"tool": "wikipedia", "query": "discount window"}],
                missing="dated discount rate",
            ),
            SYNTH,
        ]
    )
    result = research(
        "question",
        _settings("single"),
        llm=llm,
        registry=Registry([wiki]),
        trace_dir=tmp_path,
    )
    assert wiki.queries == ["discount window"]
    assert llm.calls == 3
    assert "Still missing: dated discount rate" in result.steps[0].rationale


def test_next_round_sees_prior_tool_note(tmp_path):
    class NoteTool:
        name = "fred"
        description = "fred"

        def run(self, query):
            return ToolResult([], {"note": "candidates DGS2 and DGS10"}, None)

    seen = []

    class Recording(ScriptedLLM):
        def complete_json(self, messages, schema):
            seen.append(messages[-1]["content"])
            return super().complete_json(messages, schema)

    llm = Recording(
        [
            _plan(
                "Treasury yields match more than one FRED series, so the catalog should be consulted.",
                "tool",
                [{"tool": "fred", "query": "treasury"}],
            ),
            _plan(
                "The catalog listed DGS2 and DGS10, which is enough to stop and answer from that list.",
                "finish",
                [],
                missing="",
            ),
            SYNTH,
        ]
    )
    research(
        "question",
        _settings("multi", max_steps=2),
        llm=llm,
        registry=Registry([NoteTool()]),
        trace_dir=tmp_path,
    )
    assert "candidates DGS2 and DGS10" in seen[1]


def test_synthesis_instructions_keep_time_and_support_constraints():
    from research_agent.loop import SYNTH_INSTRUCTIONS

    assert "does not date" in SYNTH_INSTRUCTIONS
    assert "no calendar year" in SYNTH_INSTRUCTIONS
    assert "does not say the claim" in SYNTH_INSTRUCTIONS
    assert "do not name a winner" in SYNTH_INSTRUCTIONS.lower()


def test_synthesis_timeout_retries_with_shorter_evidence(tmp_path):
    wiki = StubTool("wikipedia", "wiki:1")

    class TimeoutOnce(ScriptedLLM):
        def __init__(self, payloads):
            super().__init__(payloads)
            self.failed = False

        def complete_json(self, messages, schema):
            if not self.failed and messages[0]["content"].startswith("Answer only from the evidence"):
                self.failed = True
                raise TimeoutError("The read operation timed out")
            return super().complete_json(messages, schema)

    llm = TimeoutOnce(
        [
            _plan(
                "Wikipedia is the right source for this definition, and one page is enough to answer.",
                "tool",
                [{"tool": "wikipedia", "query": "discount window"}],
                missing="",
            ),
            SYNTH,
        ]
    )
    result = research(
        "question",
        _settings("single"),
        llm=llm,
        registry=Registry([wiki]),
        trace_dir=tmp_path,
    )
    assert result.error is None
    assert result.answer.answer == "From the page. Inference: This may matter later."
