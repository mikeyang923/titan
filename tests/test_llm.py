import json

from research_agent.llm import OllamaLLM, parse_object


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
