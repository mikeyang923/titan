# Titan

Local research agent for a fixed question. It chooses Wikipedia, arXiv, and FRED, then answers from the retrieved text. Facts and inferences are separate. The printed answer is built only from facts that cite retrieved ids, plus at most two inferences. The model's free-form paragraph is not shown.

```bash
uv python install 3.12
uv sync --group dev
```

Ollama on macOS: `brew install ollama`. On Linux: `curl -fsSL https://ollama.com/install.sh | sh`. Then, on either system:

```bash
ollama serve
ollama pull llama3.1:8b
uv run python agent.py "What is the Federal Reserve's discount window and how does it work?"
uv run pytest
```

`uv run pytest` was run on macOS (40 passed). Docker is not available on this machine, so the same checkout was not executed inside a Linux container. The app uses the standard library and `uv`; the only OS-specific step is installing Ollama.

`OLLAMA_MODEL` defaults to `llama3.1:8b`. `OLLAMA_HOST` defaults to `http://127.0.0.1:11434`. `FRED_API_KEY` is optional. The ten-series catalog (UNRATE, GDP, GDPC1, CPIAUCSL, FEDFUNDS, and the others in `research_agent/tools/fred.py`) is fetched from the public CSV without a key.

```bash
uv run python agent.py "question" --mode single
uv run python agent.py "question" --mode multi --max-steps 4
uv run python evals/run_batch.py --set routing
uv run python evals/run_batch.py --set reference
uv run python evals/run_batch.py --set compare
```

`--mode single` runs every tool call from one planning round, then writes the answer. `--mode multi` plans again until the model finishes, a round adds no new citation id, or `--max-steps` (default 4) is reached. Each run writes `evals/outputs/<timestamp>.json`. Paths in those files are relative to the repo root.

## Architecture

`agent.py` calls `research_agent.loop`. The loop asks Ollama (`POST /api/chat`, `stream: false`, JSON schema, temperature 0) for a plan: `why`, `missing`, `action`, and `calls`. Each call is a tool name plus a query. Tools share one registry.

- Wikipedia: Action API search, then a capped plaintext extract. For the top hit, a section whose title shares query words is appended. The Basel III lead does not contain the CET1 ratio; that figure is in a later section. Id `wiki:{pageid}`.
- arXiv: words are joined with `AND`. Parentheses and boolean syntax are dropped because spaces are `OR` and a stray `ti:(` returned HTTP 400. A query that says "recent" or contains a year adds `submittedDate:[20211130 TO 20261130]`. Id `arxiv:{id}`.
- FRED: catalog series id, or a phrase that matches one catalog description. The result states the latest observation, the date 365 days earlier, whether that date is missing, the observation used, and the computed change. Id `fred:{series_id}`.

Evidence is deduped by citation id. A fact whose id was not retrieved is unverified, not an inference. A bare id is accepted only when one retrieved id uses it. A rate or "recent years" claim with no calendar year in the fact or the cited text is unverified. At most five facts and two inferences are kept. If the model returns no usable sentence, the answer lists the retrieved titles instead.

## Routing

Five questions that are not in the reference set (`evals/routing_questions.json`). Exact tool-set match, precision, and recall are in `evals/outputs/routing_summary.json`.

| Question | Expected | Actual | Exact | Precision | Recall |
| --- | --- | --- | --- | --- | --- |
| Federal Reserve Act date | wikipedia | wikipedia | yes | 1 | 1 |
| Recent sparse-attention papers | arxiv | arxiv | yes | 1 | 1 |
| Latest CPI and the yearly change | fred | fred | yes | 1 | 1 |
| Which movie to watch | none | none, refused | yes | 1 | 1 |
| Federal funds rate and Taylor-rule papers | fred, arxiv | fred, arxiv | yes | 1 | 1 |
| Securities Exchange Act date | wikipedia | wikipedia | yes | 1 | 1 |
| Recent diffusion-model papers | arxiv | arxiv | yes | 1 | 1 |
| Best hotel in Paris | none | none, refused | yes | 1 | 1 |

8/8 exact, including three questions added after the first five. Mean precision 1. Mean recall 1.

## Reference answers

Multi-step, `llama3.1:8b`. Full traces are listed in `evals/outputs/reference_multi_summary.json`.

**1. Discount window.** The discount window lets eligible institutions borrow from the central bank to cover short-term liquidity shortages. The rate on those loans is the discount rate, distinct from the prime rate and the federal funds rate. One fact says the Fed created the window to help banks avoid bank runs. Another says that during the 2008 crisis the Fed let banks use the window without publishing their names. Sources: [Discount window](https://en.wikipedia.org/wiki/Discount_window), [Bloomberg v. Board of Governors](https://en.wikipedia.org/wiki/Bloomberg_L.P._v._Board_of_Governors_of_the_Federal_Reserve_System). The claim that the discount rate is about a percentage point above the federal funds rate was removed: the page gives no year.

**2. Basel III.** Multi-step states the minimum CET1 ratio of 4.5% of risk-weighted assets. The saved sentence still has wiki list markers ("* 4.5% Plus: * A mandatory"). Single-pass never states 4.5%. Trace: `evals/outputs/20261130T170524Z.json`.

**3. Machine learning and credit risk.** The answer describes the papers. One illustrates eight methods for default risk. Another combines tree-boosting with a spatio-temporal Gaussian process for mortgage default. A third uses linear discriminant analysis. A fourth studies missing values, noise, outliers, and label errors. The abstracts also contain sharper lines ("we find that ... are more accurate") inside the text sent to the model. The 8B model used the setup sentences. Trace: `evals/outputs/20261130T165650Z.json`.

**4. 2008 versus COVID-19.** See the comparison below.

**5. Unemployment.** The rate is 4.1% on 2026-10-01. It fell by 0.3 from 2025-09-01 to 2026-10-01. The comparison date 2025-10-01 is in the series and has no observation, so the change uses 2025-09-01 (4.4). Source: [UNRATE](https://fred.stlouisfed.org/series/UNRATE).

**6. Yield curve and recessions.** See the comparison below.

**7. Best restaurant in New York.** Refused before any tool call. "This asks for a consumer recommendation. These sources are not used to pick a winner."

**8. Quantum computing and bank encryption.** Public-key systems such as RSA, Diffie-Hellman, and elliptic-curve cryptography are vulnerable to quantum computers. Banks are working on quantum-safe links, and the cited paper discusses post-quantum cryptography for site-to-site encryption. Sources: [Public-key cryptography](https://en.wikipedia.org/wiki/Public-key_cryptography), [Quantum-safe IPsec in the banking industry](https://arxiv.org/abs/2604.12985v1). Five facts and two inferences. An earlier run, before this cap, produced 42 facts and 35 inferences.

## Single-pass versus multi-step

**Question 2** is the cleaner multi-step gain. Single-pass stops on the Basel III lead and never states a ratio. Multi-step searches "capital requirements" after the lead and states the 4.5% CET1 minimum. That difference is the section text, not a larger model.

**Question 4.** Single-pass uses only Wikipedia and stays on 2008: a "blank cheque" for banks, no cleanup of troubled banks, emergency authority under the 1913 Act, and emergency loans peaking above $1 trillion in late 2008. Its COVID sentences are inferences with no COVID source.

Multi-step adds arXiv papers and a COVID sentence grounded in those papers: the COVID response was more reactive and focused on financial stability, market volatility, social welfare, and unconventional policy. The "more proactive in 2008" line is still an inference. Trace: `evals/outputs/20261130T165728Z.json` versus `evals/outputs/20261130T165738Z.json`.

**Question 6.** Multi-step is not a better answer. Both modes say a sustained inversion has preceded US recessions and describe the short-rate versus long-rate definition. Multi-step later adds a generic unemployment definition and drops the paper's point that restoring bank profits is not shown to ensure a recovery. The extra round does not retrieve a better yield-curve paper.

## Tests

`uv run pytest`: 38 passed. External calls are mocked. The tests cover citation ids, undated rate claims, the composed answer, duplicate evidence, a round that adds nothing, arXiv query cleaning, and the routing precision/recall arithmetic.

## Limitations

The bottleneck is not one thing. For Basel III, the lead extract is about 1,200 characters and has no CET1 ratio; the 4.5% figure is in a later section. Putting that section in the evidence is what lets multi-step state the ratio. For the credit-risk papers, the abstracts already contain result sentences ("we find that ... are more accurate") inside the 1,500 characters sent to the model. The 8B model still summarized the setup instead of those sentences. For Q4 and Q6, the planner often repeats the first query. Naming a missing subtopic in the prompt is what produced the COVID search on Q4. It did not produce a better yield-curve paper on Q6.

- A citation check confirms the id was retrieved. It does not prove the sentence is entailed by that page. Question 1 still says the Fed created the discount window to avoid bank runs. The Bloomberg case page says banks feared a bank run if their borrowing were public.
- The CET1 sentence in the saved Q2 answer still contains wiki list markers.
- Question 6's extra round does not improve the answer. The FOMC sentence is stronger than a typical textbook statement of the same mechanism.
- Question 4's "more proactive" contrast is an inference, and the papers are not a matched comparison of facilities.
- Series outside the catalog still need `FRED_API_KEY`.
- Routing is eight questions, not a large benchmark. This machine has no Docker, so the Linux install path was not executed here.

## With more time

Check each fact against the cited paragraph, not only the id and a year. Ask arXiv for a phrase in the title instead of AND-ing every word. Use a FRED key for series that are not in the catalog. Score answers with a rubric instead of tool overlap. Stop a multi-step run before the empty round when the next queries are already in the trace.
