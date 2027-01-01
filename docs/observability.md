# Observability

[Back to the README](../README.md)

Every agent run can be traced, which shows the queries the agent wrote, the documents it got back, and where the time went. Tracing is off by default and controlled by one setting:

| `TRACING` | Traces go to |
|---|---|
| `none` (default) | nowhere |
| `phoenix` | Phoenix, running locally in Docker |
| `langfuse` | Langfuse Cloud |
| `both` | both, independently |

**Phoenix:**

![One agent run in Phoenix: the agent turns a vague question into its own search query](images/phoenix_trace.png)

**Langfuse**, the same question in a separate run:

![The same question in Langfuse, with the same steps](images/langfuse_trace.png)

This is `q040`: *"checkout totaly dead for evry1, do we need an IC or can my team just fix it"*. The agent rewrote it as `checkout dead incident escalation IC commander` and found `RB-26`, which plain hybrid search misses.

**Where the time goes in the Phoenix run:**

| Step | Time | Share |
|---|---|---|
| Model writes the search query | 5.2 s | 46% |
| `search_runbooks` | 0.16 s | 1% |
| Model writes the answer | 5.8 s | 52% |
| **Total** | **11.2 s** | |

**Findings:**
1. **Almost all the time is spent in the model.** A faster model would help far more than faster retrieval. Each extra search costs little by itself, but adds another model call.
2. **Traces must be sent in the background.** By default, the program waits for each step of a trace to be sent. In a test with Phoenix stopped, 5 steps took 36 seconds. With `batch=True`, they took none, with a wait of about 8 seconds at exit.
3. **Two tracing tools can silently break each other.** Both use OpenTelemetry. Without its own tracer provider, Langfuse attached itself to Phoenix's and replaced its sender: Phoenix got nothing, Langfuse got every step twice, and there was no error. Giving Langfuse its own provider fixed it, and a unit test guards it.

**How they compare in this project:**

| | Phoenix | Langfuse |
|---|---|---|
| Where it runs | On your machine: Phoenix and Postgres in Docker | Cloud: nothing to host |
| Where the data goes | Stays local | Leaves your machine |
| How it connects | Instruments LangChain globally | A callback passed to each agent run |
| Steps shown | The same | The same |
| Reading search results | Raw JSON | Formatted text |

These timings are one run on an M4 Pro, not a benchmark.

## Run it with Phoenix

1. In `.env`, set `POSTGRES_PASSWORD` and `PHOENIX_SECRET` to your own values. `openssl rand -hex 32` generates a good one for each. Phoenix needs a secret of at least 32 characters.
2. Start Phoenix and its database: `docker compose up -d phoenix`.
3. Log in at http://localhost:6006 as `admin@localhost` with the password `admin`. Phoenix asks you to change it.
4. In Settings, create a system API key. Add it to `.env` as `PHOENIX_API_KEY`, and set `TRACING=phoenix`.
5. Ask a question with `uv run sre-ask "..."` and open the `brightcart` project. If the API runs in Docker, run `docker compose up -d api` first, so it gets the new settings.

Phoenix stores its traces in Postgres and deletes them after 5 days.

## Run it with Langfuse

1. Create a project at [Langfuse Cloud](https://cloud.langfuse.com) and copy its keys.
2. In `.env`, set `LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, `LANGFUSE_BASE_URL` (it depends on your region) and `TRACING=langfuse`.
3. Ask a question with `uv run sre-ask "..."` and open the trace in your project.
