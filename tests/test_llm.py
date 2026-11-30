import json

import pytest

from research_agent.llm import OllamaLLM, message_content, parse_object


class PostHttp:
    def __init__(self, contents):
        self.contents = list(contents)
        self.calls = 0

    def post_json(self, url, payload):
        self.calls += 1
        return {"message": {"content": self.contents.pop(0)}}


def test_parse_object_extracts_embedded_json():
    assert parse_object('note {"thought": "ok", "action": "finish"} trailing')["action"] == "finish"


def test_ollama_repairs_invalid_json_once():
    http = PostHttp(
        [
            "not json",
            json.dumps({"thought": "fixed", "action": "finish", "calls": []}),
        ]
    )
    result = OllamaLLM("http://127.0.0.1:11434", "llama3.1:8b", http).complete_json([], {"type": "object"})
    assert result["thought"] == "fixed"
    assert http.calls == 2


def test_ollama_rejects_a_response_without_message_content():
    class Http:
        def __init__(self, body):
            self.body = body

        def post_json(self, url, payload):
            return self.body

    llm = OllamaLLM("http://127.0.0.1:11434", "llama3.1:8b", Http({"error": "model not found"}))
    with pytest.raises(RuntimeError, match="missing message.content: model not found"):
        llm.complete_json([], {"type": "object"})
    llm = OllamaLLM("http://127.0.0.1:11434", "llama3.1:8b", Http([]))
    with pytest.raises(RuntimeError, match="missing message.content$"):
        llm.complete_json([], {"type": "object"})


def test_empty_message_content_is_left_for_json_repair():
    assert message_content({"message": {"content": ""}}) == ""
