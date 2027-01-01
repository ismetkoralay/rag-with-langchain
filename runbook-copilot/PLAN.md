# Runbook Copilot: Project 1 plan (agentic RAG)

An on-call assistant for **Brightcart**, a fictional grocery-delivery company. An LLM agent searches SRE runbooks and postmortems with its own queries, searches again if the results are poor, then answers with citations or refuses.
The goal is to show agentic RAG, evals and observability end to end, not to solve a business problem.

**Status:** Labs 1-4 (retrieval) and Labs 5-6 (agent) and Lab 7 (LLM judge) done. Ingest, retrieval, the retrieval eval and the agent live in `src/`. Tracing works with Phoenix, Langfuse or both. The agent eval runs with `sre-eval --agent`. The judge runs with `sre-eval --judge --run <agent run>`. The API is done and runs in Docker Compose. CI runs on GitHub Actions. Next: final README. See README for results.

## Working agreement
- **The author writes the implementation code.** AI assistants explain, review, verify library APIs against current docs, and generate data and docs. They don't write large chunks of application code unless asked.
- **Keep it simple.** This is a portfolio project: the aim is to show the method. Every addition must be explainable in an interview.
- **Ask before deciding** anything that changes the design, the stack or the evaluation. Record decisions in the table below and in the README's "Design decisions".
- **Experiments live in `labs/`** (one notebook per experiment, one change each). Code moves to `src/sre_assistant/` once it's settled.

## Decisions
| Area | Choice |
|---|---|
| Agent pattern | **Tool-calling agent:** `create_agent(model, tools=[search_runbooks], system_prompt=SYSTEM_PROMPT, response_format=RunbookAnswer, middleware=[ToolCallLimitMiddleware(tool_name="search_runbooks", run_limit=3)])` |
| Generator LLM | `qwen3.5:9b` via Ollama (`CHAT_MODEL` setting); free-tier cloud as fallback (Groq) |
| Judge LLM | `gemma4:12b` (local), a different model family from the generator |
| Embeddings | `nomic-embed-text:v1.5` via Ollama (native by default, because containers on macOS normally can't use the GPU; optional Compose profile `ollama`) |
| Vector store | Qdrant in Docker. Server pinned to match the `qdrant-client` that `langchain-qdrant` requires |
| Knowledge base | 45 **synthetic** Markdown docs in `knowledge_base/` |
| Chunking | **Markdown-header + recursive** (800/100), title and section path prepended. The embedding-based `SemanticChunker` was tested in Labs 3-4 and performed about equally but ingested 3.7 times slower (22.0 s vs 6.0 s), so the simpler one was kept |
| Retrieval | **Hybrid** (dense + BM25); dense was the baseline. `search()` fetches 20 results, sorts ties in a fixed order and keeps the top 5, so results are repeatable. Ingest always stores dense + sparse vectors; the mode is chosen at search time. `TOP_K = 5` everywhere |
| Observability | **Langfuse Cloud** (Hobby) **and Arize Phoenix** (local Docker, with Postgres and login), set up by `setup_tracing()` and switched with `TRACING=langfuse\|phoenix\|both` |
| API | FastAPI: `POST /ask`, `POST /ask/stream` (SSE), `GET /healthz` |
| Evals | Plain Python metrics + own judge prompts; results saved to `evals/reports/` and pushed to Langfuse |
| Infra | Docker Compose; GitHub Actions; pytest markers `unit` / `integration` / `eval` |

## Architecture
```mermaid
flowchart LR
  Q[question] --> M[LLM agent]
  M -- "search_runbooks(query)" --> T[(Qdrant top-5)]
  T -- chunks + doc_ids --> M
  M -- results good enough --> A[answer + citations]
  M -- nothing relevant after max searches --> X[refuse]
```

**Ingest (offline):**
1. Load Markdown; YAML front matter becomes metadata.
2. Chunk: header split, then recursive split; prepend the title and section path; copy the doc metadata onto every chunk.
3. Embed and upsert with deterministic ids `uuid5(NAMESPACE_URL, f"{doc_id}:{chunk_index}")`.
4. **One collection per chunker** (`knowledge_base` for header + recursive, `knowledge_base_semantic` for semantic), with `force_recreate=True` when its chunking changes. Every collection is ingested in hybrid mode (dense + sparse BM25 vectors), so the same collection serves both dense and hybrid search.

**Tool `search_runbooks(query: str)`:** the model writes the query, and the tool calls `search()` from `retrieval/store.py`. The model sees each chunk's `doc_id` (for citations) and text, which already starts with the title and section path. It doesn't see the score, because hybrid scores come from rank and can't signal relevance. The documents are also returned as an artifact for the evals and debugging. The docstring tells the model what the knowledge base contains, because the model reads it to decide when to search.

**System prompt (`agent/prompts.py`):** sets the agent's rules. Always search first; use only facts from the search results; cite every `doc_id` used; search again with different terms if the results are poor; refuse if nothing answers the question. It never contains golden-set questions or answers.

**Structured output `RunbookAnswer`:**
| Field | Type | Notes |
|---|---|---|
| `decision` | `"answered" \| "refused"` | Drives the refusal metrics |
| `answer` | `str` | Empty or a short reason when refused |
| `citations` | `list[str]` | `doc_id`s actually used; empty when refused |

**How the structured output works:** `ToolStrategy` adds `RunbookAnswer` as a tool. Ollama's OpenAI-compatible API ignores `tool_choice`, so the system prompt tells the model to call it. If it still replies in plain text, a second call formats the reply.

**Keep the core as a plain function** `answer_question(agent, query)`, which returns the answer, the queries and the found `doc_id`s, with FastAPI as a thin layer on top. `queries` includes searches blocked by the limit, so count the executed searches separately. The later MCP project then wraps the same function.

## API
- `POST /ask` returns `{request_id, decision, answer, citations, searches: [queries], latency_ms}`. `request_id` is our own id, because it also exists when tracing is off.
- `POST /ask/stream` sends SSE events:
  - `search`: the query the agent wrote
  - `results`: the `doc_id`s that came back
  - `final`: same JSON as `/ask`
  - `error`

  Built on `stream_answer()`, which uses the agent's `astream(..., stream_mode=["updates", "values"], version="v2")`: `updates` gives the steps, the last `values` gives the final state. Single tokens aren't streamed, because the answer is JSON.

## Evals
Data: `evals/golden_set.jsonl` (50 items: 25 single-doc, 5 multi-doc, 10 rewrite, 10 out-of-scope). Judge rubrics: `evals/judge_rubrics.md`.

| Group | Metrics | Scope |
|---|---|---|
| Retrieval (labs) | hit@5, recall@5, precision@5, MRR on deduplicated `doc_id`s | 40 answerable items; the user's question sent straight to the tool |
| Agent retrieval | the same metrics on the **union of all tool results** | Shows what the agent's own queries added |
| Citations | citation precision / recall vs `expected_doc_ids` | Answered items |
| Agent behaviour | refuse precision / recall / F1 (positive = refuse), decision accuracy | All 50 items |
| Search behaviour | searches per question (mean, and per slice); did the last search find the right doc | Especially the `rewrite` slice |
| Answer (LLM-as-a-judge) | correctness (1-5) as the main score, faithfulness (0/1) to flag answers for a manual check | Answered items only |
| Ops | latency p50/p95, tokens, tool calls per question | All |

**Conventions:**
- Labels are per document, so chunking changes never invalidate them.
- Out-of-scope items are excluded from retrieval metrics.
- Precision divides by the number of docs returned.
- A refusal with citations counts as a bug.

**Experiment plan (`labs/`):**
| Lab | Change | Status |
|---|---|---|
| 1 | Dense + header/recursive | Done: hit@5 0.925, recall@5 0.875, MRR 0.842 |
| 2 | Hybrid retrieval | Done: hit@5 0.950, recall@5 0.912, MRR 0.879 |
| 3 | Semantic chunking (dense) | Done: hit@5 0.925, recall@5 0.875, MRR 0.850 |
| 4 | Semantic chunking (hybrid) | Done: hit@5 0.975, recall@5 0.925, MRR 0.869 |
| 5 | First agent run on 10 questions | Done: 10 of 10 correct decisions |
| 6 | Agent: `run_limit` 1 vs 3, on all 50 questions | Done: decision accuracy 0.88 vs 0.94, recall 0.912 vs 0.975 |
| 7 | LLM judge on the 37 answered questions | Done: correctness 4.30 of 5, 81% score 4 or 5; within 1 point of the labels on 9 of 10 |

**Known findings to test against:**
- Process docs (RB-26) lose to topic docs: q024 and q040 miss in hybrid search, but the agent's own queries found them in Lab 5.
- Multi-doc recall is 0.80 with hybrid search.
- Dense top scores almost separate out-of-scope from answerable questions; hybrid scores don't.
- q028: the agent answered only one of two parts, although it found both docs.
- q014, q020, q033: right doc, wrong section. The agent refused after one search (Lab 6).
- q036: gave rollback commands for `checkout-api` instead of the order service, but counts as a correct decision (Lab 6).

## Tests
- **unit** (no network):
  - loader and front-matter parsing, chunker, chunk ids, metric functions (on hand-computed toy data), schemas, SSE formatter
  - the agent with a fake model that emits tool calls. `GenericFakeChatModel` has no `bind_tools`, so subclass it with `def bind_tools(self, tools, **kw): return self`
- **integration:** real embeddings (Ollama) and a throwaway Qdrant started by Testcontainers, on `tests/fixtures/kb/` (5 docs); `tests/fixtures/retrieval_cases.jsonl` must hit the top 3. API tests use FastAPI's `TestClient`, which also runs the startup code, and a fake model.
- **eval:** `pytest -m eval` runs the 10 `smoke: true` golden items against a real model, with thresholds.
- **CI:** three jobs on every pull request and push to `main`. `check`: ruff, format, mypy, unit tests. `integration`: Testcontainers starts Qdrant; embeddings come from the `ollama` service in `compose.yml`, with only `nomic-embed-text:v1.5`. `docker`: the image is built and started, then `/healthz` is called. No eval in CI: the runner can't run `qwen3.5:9b`, and another model's scores wouldn't be comparable with the labs.

## Milestones
Each milestone only uses what earlier ones built.
- [x] Synthetic knowledge base, golden set, fixtures
- [x] Lab 1: dense retrieval baseline (notebook)
- [x] Config: `config.py` (pydantic-settings, `.env` at the repo root), `.env.example`
- [x] Ingest in `src/`: loader, chunkers, `ingest()` + `sre-ingest` CLI; first unit tests (pytest + markers)
- [x] Retrieval eval in `src/`: `retrieval/store.py`, `evals/metrics.py` (unit-tested), `run_evals.py` + `sre-eval`; reproduces Lab 1
- [x] Lab 2: hybrid retrieval (same collection, `sre-eval --mode hybrid`)
- [x] Labs 3-4: semantic chunking (dense and hybrid)
- [x] Search tool `search_runbooks` + integration tests on the fixture corpus
- [x] Agent: `get_chat_model()` in `llm.py`, `create_agent` + tool + system prompt + `RunbookAnswer` + `ToolCallLimitMiddleware` (tried in Lab 5 first)
- [x] Tracing with Phoenix, off by default (used to debug the agent from here on)
- [x] Tracing with Langfuse, alone or with Phoenix (`TRACING=both` needs Langfuse to have its own `TracerProvider`)
- [x] Agent unit tests with a fake tool-calling model
- [x] Lab 6: agent eval (citations, refusals, searches, all-results retrieval) on all 50 questions
- [x] Agent eval in `src/` (`metrics.py`, `run_evals.py`, `sre-eval --agent`); reproduces Lab 6
- [x] LLM-as-a-judge (`judges.py`, `get_judge_model()` in `llm.py`) + agreement check against 10 labelled answers
- [x] FastAPI `/ask` and `/ask/stream`; per-request JSON logs; tests
- [ ] Optional: conversation history with a LangGraph Postgres checkpointer (`brightcart` database, one `thread_id` per conversation). `answer_question()` must then read only the current question's messages, and evals must run without history
- [x] Compose: API, Qdrant, Phoenix; optional `ollama` profile (needs about 12 GB for the Docker VM)
- [x] GitHub Actions CI (checks, integration tests, image build)
- [ ] README final: results tables, trace screenshots, limitations

## Repo layout
```
knowledge_base/                  # 45 synthetic docs: the only thing ingested
labs/                            # experiment notebooks
src/sre_assistant/               # application code
evals/reports/                   # saved eval runs + results.csv
tests/unit/                      # unit tests
tests/integration/               # real Qdrant (Testcontainers) + Ollama embeddings
tests/fixtures/                  # 5-doc corpus + retrieval cases
runbook-copilot/
  PLAN.md                        # this file
  data/README.md                 # data card
  data/world_bible.md            # canonical facts the docs were written from (never ingest)
  evals/golden_set.jsonl, judge_rubrics.md
Dockerfile, compose.yml, pyproject.toml, README.md
```

## Out of scope (README "future work")
Frontend, reranker, LLM-based chunking, Notion source, self-hosted Langfuse, RAGAS/DeepEval, cloud deploy, guardrails.
**Later projects:** P2 LLM classifier (decide after P1); P3 tool/multi-agent flow (LangGraph + MCP server wrapping P1 + human-in-the-loop).
