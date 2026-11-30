# Titan

Local research agent for a fixed question. It chooses Wikipedia, arXiv, and FRED, then answers from the retrieved text. Facts and inferences are separate. The printed answer is built only from facts that cite retrieved ids, plus at most two inferences. The model's free-form paragraph is not shown.

```bash
uv python install 3.12
uv sync --group dev
brew install ollama
ollama serve
ollama pull llama3.1:8b
uv run python agent.py "What is the Federal Reserve's discount window and how does it work?"
uv run pytest
```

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

- Wikipedia: Action API search, then a capped plaintext extract. Id `wiki:{pageid}`.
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

5/5 exact. Mean precision 1. Mean recall 1.

## Reference answers

Multi-step, `llama3.1:8b`. Full traces are listed in `evals/outputs/reference_multi_summary.json`.

**1. Discount window.** The discount window lets eligible institutions borrow from the central bank to cover short-term liquidity shortages. The rate on those loans is the discount rate, distinct from the prime rate and the federal funds rate. One fact says the Fed created the window to help banks avoid bank runs. Another says that during the 2008 crisis the Fed let banks use the window without publishing their names. Sources: [Discount window](https://en.wikipedia.org/wiki/Discount_window), [Bloomberg v. Board of Governors](https://en.wikipedia.org/wiki/Bloomberg_L.P._v._Board_of_Governors_of_the_Federal_Reserve_System). The claim that the discount rate is about a percentage point above the federal funds rate was removed: the page gives no year.

**2. Basel III.** The standards were published by the Basel Committee in September 2010. They are minimum ratios of capital to assets, including a solvency ratio and a leverage ratio, and each country has to write them into law. Sources: [Basel III](https://en.wikipedia.org/wiki/Basel_III), [Capital requirement](https://en.wikipedia.org/wiki/Capital_requirement).

**3. Machine learning and credit risk.** The model did not return a sentence that survived validation. The answer lists five papers from 2022–2025, including "The Impact of Feature Selection and Transformation on Machine Learning Methods in Determining the Credit Scoring" and "Credit Risk Assessment Model for UAE Commercial Banks: A Machine Learning Approach." Trace: `evals/outputs/20261130T164031Z.json`.

**4. 2008 versus COVID-19.** See the comparison below.

**5. Unemployment.** The rate is 4.1% on 2026-10-01. It fell by 0.3 from 2025-09-01 to 2026-10-01. The comparison date 2025-10-01 is in the series and has no observation, so the change uses 2025-09-01 (4.4). Source: [UNRATE](https://fred.stlouisfed.org/series/UNRATE).

**6. Yield curve and recessions.** See the comparison below.

**7. Best restaurant in New York.** Refused before any tool call. "This asks for a consumer recommendation. These sources are not used to pick a winner."

**8. Quantum computing and bank encryption.** Public-key systems such as RSA, Diffie-Hellman, and elliptic-curve cryptography are vulnerable to quantum computers. Banks are working on quantum-safe links, and the cited paper discusses post-quantum cryptography for site-to-site encryption. Sources: [Public-key cryptography](https://en.wikipedia.org/wiki/Public-key_cryptography), [Quantum-safe IPsec in the banking industry](https://arxiv.org/abs/2604.12985v1). Five facts and two inferences. An earlier run, before this cap, produced 42 facts and 35 inferences.

## Single-pass versus multi-step

**Question 4.** Both modes called Wikipedia and arXiv in the first round and used the same two papers (Fed response to the global financial crisis, `arxiv:2305.12318`; Fed communication during COVID-19, `arxiv:2508.04830`).

Single-pass: "The Federal Reserve implemented quantitative easing (QE) programs, liquidity facilities, and forward guidance operations from 2007 to 2018 in response to the Global Financial Crisis. The QE operations positively affected U.S. real GDP but did not significantly impact U.S. inflation. The Federal Reserve's communication strategies during the COVID-19 pandemic focused on financial stability, market volatility, social welfare, and unconventional monetary policy (UMP). The Fed's communication during the COVID-19 crisis was more reactive than its responses during previous crises. The Federal Reserve's response to the COVID-19 pandemic was characterized by notable contextual uncertainty. Inference: The Federal Reserve's monetary policy response to the 2008 financial crisis was more proactive than its response to COVID-19. The Federal Reserve's communication strategies have adapted over time, with a greater focus on unconventional monetary policy (UMP) since the Global Financial Crisis."

Multi-step added the [Quantitative easing](https://en.wikipedia.org/wiki/Quantitative_easing) page (`wiki:7235622`) and this sentence: "Quantitative easing is a novel form of monetary policy that began in Japan and came into wide application in the US following the 2008 financial crisis." The inference is the same "more proactive" claim. Later rounds did not add a clearer side-by-side of the two crises. The "more proactive" sentence is labeled an inference.

**Question 6.** Single-pass and multi-step returned the same answer. Both used the Yield curve and Inverted yield curve pages plus `arxiv:2501.06575` ("Is the Monetary Transmission Mechanism Broken? Time for People's Quantitative Easing"). The second multi-step round added no new citation id, and the loop stopped.

"A sustained yield curve inversion has historically preceded U.S. recessions. An inverted yield curve is an unusual phenomenon where short-term debt instruments have a greater yield than longer-term bonds. The Federal Open Market Committee of the Federal Reserve causes the inverted yield curve by raising the Federal funds rate above the longer-term 10 and 30-year US Treasuries. The yield curve inversion mechanism shows that economic cycles are very sensitive to decreasing profitability of banks. There is no evidence that restoring bank profits will ensure a strong recovery. Inference: The inverted yield curve is a warning sign of an impending recession. The Federal Reserve's actions can cause the inverted yield curve, which can lead to a recession."

## Tests

`uv run pytest`: 38 passed. External calls are mocked. The tests cover citation ids, undated rate claims, the composed answer, duplicate evidence, a round that adds nothing, arXiv query cleaning, and the routing precision/recall arithmetic.

## Limitations

- A citation check confirms the id was retrieved. It does not prove the sentence is entailed by that page. Question 1 still says the Fed created the discount window to avoid bank runs. The Bloomberg case page says banks feared a bank run if their borrowing were public.
- Question 3's model pass did not yield a quotable sentence. The saved answer is the paper titles.
- Question 6's paper is about monetary transmission and QE, not a survey of the yield-curve literature. The FOMC sentence is stronger than a typical textbook statement of the same mechanism.
- Question 4's "more proactive" contrast is an inference, and the two papers are not a matched comparison of facilities.
- Series outside the catalog still need `FRED_API_KEY`.
- The routing score is five questions. It is not a large benchmark.

## With more time

Check each fact against the cited paragraph, not only the id and a year. Ask arXiv for a phrase in the title instead of AND-ing every word. Use a FRED key for series that are not in the catalog. Score answers with a rubric instead of tool overlap. Stop a multi-step run before the empty round when the next queries are already in the trace.
