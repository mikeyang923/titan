# Research agent plan

Approved changes now in the code: `prompt-log.md` and `evals/outputs/` are tracked. Logging failures are printed and shown on prompt submit. Single-pass runs every tool call from the one planning round. Facts with invalid citations are marked unverified, not moved to inferences. Every run writes a JSON trace. FRED series ids are read from the public CSV without an API key; `FRED_API_KEY` adds phrase search. The eight questions are in `evals/questions.json`.

Status: the agent, routing eval, eight-question run, and Q4/Q6 comparison are in `evals/outputs/`. The README reports the actual answers.

Measured on this machine (2026-11-30):

| Check | Result |
| --- | --- |
| CPU | Apple Silicon (`arm64`) |
| RAM | 48 GB (`hw.memsize` = 51539607552) |
| System Python | 3.9.6 at `/usr/bin/python3` — below the 3.11 requirement |
| Python 3.11+ | Not installed. `uv` 0.11.16 can download CPython 3.12.13 |
| Ollama | Not installed. Nothing is listening on `127.0.0.1:11434` |
| pytest | Not installed on the system interpreter |

Runtime target after approval: CPython 3.12 via `uv`, Ollama at `http://127.0.0.1:11434`, default model `llama3.1:8b` (override with `OLLAMA_MODEL`). That model is the one in Ollama's structured-output example. An 8B model is small relative to 48 GB RAM. Nothing is pulled until this plan is approved.

## Logging

`prompt-log.md` stays append-only and gitignored.

- `beforeSubmitPrompt` appends the user prompt.
- `afterAgentResponse` appends the final assistant message (`text` only).
- Script: `.cursor/hooks/log-prompt.py`. Config: `.cursor/hooks.json`.
- `.cursor/rules/prompt-log.mdc` tells the agent not to rewrite the file.
- Thinking blocks are not logged. `afterAgentThought` is a different event and is not hooked.
- The hook prints `{"continue": true}` and exits 0 on failure, so a log error cannot block chat.

Verified against a temp file: user, assistant, and a second user appended in order; a thinking payload and a blank prompt did not; the real `prompt-log.md` checksum did not change. This reply itself is logged only after the turn ends, when Cursor runs `afterAgentResponse`.

## Architecture

Custom plan-execute-observe loop. No agent framework.

Ollama's chat API accepts a `tools` array, and also accepts `format` as `"json"` or a JSON schema (`POST /api/chat`, `stream: false`). This agent uses the schema path, not Ollama's built-in tool loop. The brief asks for our own loop, a tool registry, and traces that include the decision rationale. The provider interface is one method, so a second backend is a new class.

```mermaid
flowchart TD
  q[Question] --> plan[Plan structured action]
  plan -->|tool| gate{New query and budget left}
  gate -->|no| skip[Record skip]
  gate -->|yes| run[Execute tool]
  run --> obs[Store evidence]
  obs --> plan
  plan -->|finish| syn[Synthesize]
  skip --> syn
  syn --> val[Keep only known citation ids]
  val --> out[Answer and JSON trace]
```

Two LLM calls have fixed schemas, temperature 0:

1. **Plan.** `thought`, `action` (`tool` or `finish`), `tool`, `arguments`.
2. **Synthesize.** `answer`, `facts` (each with `citation_ids`), `inferences`, `citation_ids`.

Tools mint citation ids. The synthesizer does not. After synthesis, any id that is not in this run's evidence is removed and recorded on the trace. A fact that loses its last valid id is moved to `inferences`. The answer text is not rewritten to hide that; the trace shows the drop.

**Single-pass:** one plan, run the requested tools once, synthesize.

**Multi-step:** repeat until `finish` or `max_steps` (default 4).

Comparison output is the two traces plus counts taken from them (steps, tools, valid citation ids). No separate quality score. Scores would be an extra judge we do not have.

HTTP is `urllib` plus a 20-line retry helper. Tools take that client as an argument so tests pass a fake. No `httpx`, no Pydantic, no LangGraph. pytest is the only third-party package, and it is a dev dependency.

### Tools

Wikipedia and arXiv are always registered. They need no key.

| Tool | API | Behavior |
| --- | --- | --- |
| `wikipedia` | Action API `list=search`, then REST summary and a capped plaintext extract | Ids `wiki:{pageid}`. Extract capped so a long article cannot fill the prompt. |
| `arxiv` | `https://export.arxiv.org/api/query` | Ids `arxiv:{id}`. `max_results` capped at 5. Atom parsed with `xml.etree`. |
| `fred` | `fred/series/search` and `fred/series/observations`, `file_type=json` | Registered only when `FRED_API_KEY` is set. Ids `fred:{series_id}`. |

arXiv's API terms allow at most one request every three seconds, on one connection, across machines you control ([Terms of Use](https://info.arxiv.org/help/api/tou.html)). The client is synchronous and waits 3 seconds between arXiv calls.

FRED requires `api_key` on every request. A missing key is HTTP 400 ([API key](https://fred.stlouisfed.org/docs/api/api_key.html), [errors](https://fred.stlouisfed.org/docs/api/fred/errors.html)). Their published limit is 120 requests per minute. The key stays in the environment. It is never written to the repo. Without the key, `python agent.py` still runs on Wikipedia and arXiv.

Wikimedia and arXiv both expect an identifying `User-Agent`. One shared client header covers both.

### Bounds

| Control | Default |
| --- | --- |
| `max_steps` | 4 |
| Tool timeout | 20s |
| LLM timeout | 120s |
| Retries | 2, on timeout, 429, and 5xx only |
| Dedup key | tool name + canonical JSON arguments |
| Duplicate or exhausted budget | Record a skip observation and keep going |
| Tool exception | Caught, stored on the step, loop continues |
| Ollama down | Exit with the connection error. There is no honest answer without the model. |

## Repository

```
agent.py                      # python agent.py "question"
pyproject.toml                # requires-python >=3.11, pytest dev dep
README.md
research_agent/
  config.py
  models.py
  http.py
  llm.py
  loop.py
  trace.py
  tools/
    base.py
    registry.py
    wikipedia.py
    arxiv.py
    fred.py
tests/
evals/questions.json          # supplied by you, not invented here
evals/outputs/                # gitignored run artifacts
```

CLI: `python agent.py "question" [--mode single|multi] [--trace evals/outputs/run.json]`.

`README.md` gets the run steps, env vars, and how to run pytest. That is the only operator doc.

## Interfaces

```python
class LLM(Protocol):
    def complete(self, messages: list[Message], schema: dict) -> str: ...

class Tool(Protocol):
    name: str
    description: str
    parameters: dict
    def run(self, arguments: dict) -> ToolResult: ...

@dataclass
class Evidence:
    citation_id: str
    source: str
    title: str
    text: str
    url: str

@dataclass
class StepTrace:
    rationale: str
    tool: str | None
    arguments: dict | None
    output: dict | None
    error: str | None
```

Trace file: question, mode, model, steps, evidence, answer, dropped citation ids, timings. Raw tool payloads are stored on the step. Rationale is the planner `thought`, not a second summary.

## Milestones

```mermaid
flowchart LR
  t1[Tier 1 working agent] --> t2[Tier 2 bounds and traces]
  t2 --> t3[Tier 3 registry and routing]
  t3 --> ev[Run the supplied questions]
```

| Step | Time | Done when |
| --- | --- | --- |
| M1 Tier 1 | ~45 min | 3.12 venv, Ollama installed, model pulled, Wikipedia + arXiv, loop, CLI prints an answer with citation ids. One mocked test per parser and one scripted loop test. |
| M2 Tier 2 | ~30 min | Dedup, timeouts, retries, step cap, JSON trace, fact vs inference, invalid citation ids removed. |
| M3 Tier 3 | ~25 min | FRED behind the env var, registry test that a new tool appears in the planner schema, `--mode single\|multi` writes both traces. |
| M4 Eval | ~20 min | Run the eight questions you supply. Save the traces. Compare single-pass vs multi-step on at least two of them. |

M4 does not start from questions I write. The prompt says there are eight mandatory reference questions and does not include the text. I will not invent them, and I will not copy a question list from another project.

## Requirement coverage

| Requirement | Where |
| --- | --- |
| `python agent.py "question"`, no paid key | CLI. Wikipedia + arXiv are the default path. |
| Python 3.11+, few dependencies | uv CPython 3.12. Runtime deps: none. pytest is dev-only. |
| Configurable model and provider | `OLLAMA_MODEL`, `OLLAMA_HOST`, `LLM` protocol |
| Wikipedia, arXiv, FRED | First two always. FRED when `FRED_API_KEY` is set. |
| Tool interface and registry | `Tool` + registry builds the planner schema |
| Plan-execute-observe | `loop.py` |
| Typed models, structured outputs | dataclasses + Ollama `format` schema |
| Bounds, dedup, timeout, retry, degradation | config table above |
| Citations, facts vs inference | synthesizer schema + id check |
| JSON traces | `trace.py` |
| pytest, mocked I/O | fake HTTP client and fake LLM |
| Tier 1, then 2, then 3 | M1–M3 |
| Eight questions, real outputs | M4, after you paste them |
| Single-pass vs multi-step on two questions | `--mode` and two saved traces |

## Risks

| Risk | Mitigation |
| --- | --- |
| Ollama is not installed and no model is pulled | M1 installs it and pulls `llama3.1:8b` only after approval. |
| Schema JSON is still malformed | One repair call. If that fails, the trace records the error and the process exits non-zero. |
| Planner loops or repeats a query | Dedup plus `max_steps`. |
| Model cites an id it did not retrieve | Drop the id. Move an uncited fact to inferences. |
| arXiv 503 or a slow first model load | Retry twice. LLM timeout 120s covers the first load. |
| FRED key absent | Tool is not offered to the planner. Economic questions say the series was not retrieved. |
| Eight questions unknown | Blocker for M4 only. |
| Live answers vary between runs | Tests use fakes. Eval saves the actual trace and does not check in a golden answer. |

## Waiting on approval

I will not add application code until you approve this plan. To run M4 I need the eight question strings. FRED stays off unless you set `FRED_API_KEY` yourself.
