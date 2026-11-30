# Titan

Local research agent. It plans tool calls, reads Wikipedia, arXiv, and FRED, and writes an answer that separates retrieved facts from inference.

```bash
uv python install 3.12
uv sync --group dev
brew install ollama
ollama serve
ollama pull llama3.1:8b
uv run python agent.py "What is the Federal Reserve's discount window and how does it work?"
```

Every run writes a JSON trace under `evals/outputs/`. That directory is part of the submission. `prompt-log.md` is the session log and is also tracked.

```bash
uv run python agent.py "question" --mode single
uv run python agent.py "question" --mode multi --max-steps 4
uv run pytest
```

`--mode single` executes every tool call from one planning round, then synthesizes. `--mode multi` plans again until the model finishes or `--max-steps` is reached.

| Env | Default | Purpose |
| --- | --- | --- |
| `OLLAMA_HOST` | `http://127.0.0.1:11434` | Ollama server |
| `OLLAMA_MODEL` | `llama3.1:8b` | Model name |
| `RESEARCH_MAX_STEPS` | `4` | Planning rounds in multi mode |
| `FRED_API_KEY` | unset | Optional. The built-in series catalog is fetched from the public CSV without a key. The key searches the rest of FRED. |

Routing questions, separate from the eight reference questions, are in `evals/routing_questions.json`.

```bash
uv run python evals/run_batch.py --set routing
uv run python evals/run_batch.py --set reference
uv run python evals/run_batch.py --set compare
```

Facts whose citation ids are missing from the evidence are marked `unverified`. They are not treated as inferences. The eight reference questions are in `evals/questions.json`.

`.cursor/hooks/log-prompt.py` appends each prompt and assistant reply to `prompt-log.md`. A write failure is printed to stderr and shown on prompt submit. Do not rewrite that file.
