import json

from research_agent.http import HttpClient


def parse_object(text: str) -> dict:
    raw = text.strip()
    try:
        value = json.loads(raw)
    except json.JSONDecodeError:
        start = raw.find("{")
        end = raw.rfind("}")
        if start < 0 or end <= start:
            raise
        value = json.loads(raw[start : end + 1])
    if not isinstance(value, dict):
        raise json.JSONDecodeError("expected a JSON object", raw, 0)
    return value


class OllamaLLM:
    def __init__(self, host: str, model: str, http: HttpClient):
        self.host = host.rstrip("/")
        self.model = model
        self.http = http

    def complete_json(self, messages: list[dict], schema: dict) -> dict:
        text = self._complete(messages, schema)
        try:
            return parse_object(text)
        except json.JSONDecodeError:
            repair = messages + [
                {"role": "assistant", "content": text},
                {"role": "user", "content": "Return one JSON object matching the schema."},
            ]
            return parse_object(self._complete(repair, schema))

    def _complete(self, messages: list[dict], schema: dict) -> str:
        body = self.http.post_json(
            f"{self.host}/api/chat",
            {
                "model": self.model,
                "messages": messages,
                "stream": False,
                "format": schema,
                "options": {"temperature": 0},
            },
        )
        return message_content(body)


def message_content(body: object) -> str:
    message = body.get("message") if isinstance(body, dict) else None
    content = message.get("content") if isinstance(message, dict) else None
    if isinstance(content, str):
        return content
    detail = ""
    if isinstance(body, dict):
        error = body.get("error")
        if isinstance(error, str) and error:
            detail = f": {error}"
    raise RuntimeError(f"Ollama chat response missing message.content{detail}")
