# Lab reports

[Back to the README](../README.md)

Each lab is one experiment with one change, compared against the baseline. The notebooks are in [`labs/`](../labs/), and the saved runs are in [`evals/reports/`](../evals/reports/).

- [How the numbers work](#how-the-numbers-work)
- [Experiment summary](#experiment-summary)
- [Lab 1: Dense retrieval baseline](#lab-1-dense-retrieval-baseline)
- [Lab 2: Hybrid retrieval](#lab-2-hybrid-retrieval)
- [Labs 3-4: Semantic chunking](#labs-3-4-semantic-chunking)
- [Lab 5: First agent run](#lab-5-first-agent-run)
- [Lab 6: Agent on all 50 questions, 1 vs 3 searches](#lab-6-agent-on-all-50-questions-1-vs-3-searches)
- [Lab 7: LLM as a judge](#lab-7-llm-as-a-judge)

---

## How the numbers work

| Group | Metric | Question it answers |
|---|---|---|
| Retrieval | **hit@k** | Did at least one right doc reach the top k? |
| | **recall@k** | What share of the right docs did we find? |
| | **precision@k** | How much of what we returned was right? |
| | **MRR** | How high was the first right doc? |
| Answer (LLM-as-a-judge) | **Correctness** (1-5) | Does the answer match the reference answer? |
| | Faithfulness (0/1) | Does every claim have evidence? Used to pick answers to check by hand |
| Agent | Refuse precision / recall / F1, decision accuracy | Does it refuse when it should, and only then? |
| | Citation precision / recall | Did the agent cite the right docs, and only those? |
| | Searches per question, query quality | Does it retry on vague questions, and does the retry find the right doc? |

**Conventions:**
- Retrieved chunks are deduplicated to a ranked list of `doc_id`s before scoring.
- `k` is the same for retrieval and metrics (`TOP_K = 5`).
- Precision divides by the number of docs actually returned.
- Out-of-scope items are excluded from retrieval metrics.

**How to read the results:**

| Pattern | Meaning |
|---|---|
| hit high, MRR low | The right doc is found but ranked low, so improve ranking |
| hit low | The right doc isn't found at all, so look at chunking, embeddings or the query |
| recall low only on `multi_doc` | The second doc gets pushed out of the top k |
| precision always ~0.5 | Expected: most questions have exactly one right doc |

---

## Experiment summary

| # | Chunking | Retrieval | hit@5 | recall@5 | MRR | Notes |
|---|---|---|---|---|---|---|
| 1 | Header + recursive (800/100) | Dense | **0.925** | **0.875** | **0.842** | Baseline |
| 2 | Header + recursive (800/100) | Hybrid (dense + BM25) | **0.950** | **0.912** | **0.879** | Fewer misses, better ranking. **Used by the agent** |
| 3 | Semantic (`SemanticChunker`) | Dense | **0.925** | **0.875** | **0.850** | About equal to Lab 1 |
| 4 | Semantic (`SemanticChunker`) | Hybrid (dense + BM25) | **0.975** | **0.925** | **0.869** | One more hit than Lab 2, slightly worse ranking |

Metrics are over the 40 answerable golden items, so one question is worth 0.025 of hit@5. Labs 5 and 6 test the agent, so they have their own tables below.

## Lab 1: Dense retrieval baseline

**Setup:** Markdown-header split, then a recursive split (800 chars, 100 overlap). The doc title and section path are prepended to each chunk. `nomic-embed-text:v1.5`, top-5.

| Slice | hit@5 | recall@5 | precision@5 | MRR |
|---|---|---|---|---|
| `single_doc` | 0.920 | 0.920 | 0.500 | 0.807 |
| `multi_doc` | 1.000 | 0.700 | 1.000 | 1.000 |
| `rewrite` | 0.900 | 0.850 | 0.558 | 0.850 |
| **All answerable** | **0.925** | **0.875** | **0.577** | **0.842** |

**Findings:**
1. **Cross-cutting process docs lose to topic docs.** Both misses on `RB-26` (severity levels) came from questions full of payment or checkout words, so payment and checkout docs ranked higher. Questions always arrive wrapped in a domain, and the domain words outweigh the process words.
2. **Vocabulary mismatch.** "Backup payment provider" doesn't retrieve the runbook titled "PSP failover: PayNimbus to OrbitPay". This is what the agent's own follow-up queries should fix.
3. **Multi-doc recall is the weak spot (0.70).** The first doc is always right, but the second one is often pushed out of the top 5.
4. **Similarity scores almost separate out-of-scope questions.** Answerable top scores are roughly 0.65-0.84 and out-of-scope roughly 0.44-0.67, overlapping only in a narrow band. A low score is a strong refusal signal, but not a safe threshold on its own, which is why the refuse decision is left to the LLM.
5. **Check labels before tuning.** One "miss" retrieved the postmortem of exactly that incident, which is a correct answer. The label was widened.

**Next:** hybrid retrieval should help questions with exact identifiers (alert names, error codes). The agent's ability to search again with its own wording should help findings 1 and 2.

Lab 1 measures the tool on the user's original wording, which is effectively the agent's first search.

## Lab 2: Hybrid retrieval

**Setup:** same collection and chunks as Lab 1. Only the search mode changes: dense and BM25 results are merged by Qdrant with Reciprocal Rank Fusion (RRF). Top-5.

| Slice | hit@5 | recall@5 | precision@5 | MRR |
|---|---|---|---|---|
| `single_doc` | 0.960 | 0.960 | 0.473 | 0.867 |
| `multi_doc` | 1.000 | 0.800 | 0.933 | 1.000 |
| `rewrite` | 0.900 | 0.850 | 0.458 | 0.850 |
| **All answerable** | **0.950** | **0.912** | **0.527** | **0.879** |

**Findings:**
1. **Hybrid finds more.** Misses drop from 3 of 40 questions to 2. It now finds the "backup payment provider" question (`q008`). `q024` and `q040` still miss `RB-26`, because their payment and checkout wording pulls in topic docs.
2. **Exact identifiers rank better.** Questions naming `INC-2026-055` and `ks.search.fuzzy` now get the right doc first instead of second.
3. **It isn't better on every question.** Recall improves on 4 questions and drops on 2 (`q028`, `q036`), where the second expected doc falls out of the top 5.
4. **Lower precision is expected.** Hybrid returns more distinct docs per question (2.3 vs 2.1), and most questions have only one right doc.
5. **Hybrid scores can't signal refusal.** RRF scores depend on rank, not similarity: 2 of the 10 out-of-scope questions get the maximum score of 1.0. Lab 1's score finding applies to dense search only.
6. **Ties made results random.** RRF gives many chunks equal scores, and Qdrant returned them in a different order on each run, enough to change hit@5. `search()` now fetches 20 results, sorts ties in a fixed order and keeps the top 5, so repeated runs give identical results.

**Next:** semantic chunking, in dense and hybrid mode, to see whether different chunk boundaries improve multi-doc recall.

## Labs 3-4: Semantic chunking

**Setup:** same header split, prepended title and section path, and search as Labs 1-2. Only the splitter inside each section changes: `SemanticChunker` with a 95th percentile breakpoint and a 200-character minimum. Lab 3 is dense, Lab 4 is hybrid.

| Chunker | Chunks | Min length | Median | Max | Ingest time |
|---|---|---|---|---|---|
| Header + recursive | 465 | 81 | 447 | 921 | **6.0 s** |
| Semantic | 540 | 72 | 340 | 2,014 | **22.0 s** |

Lengths are in characters. Ingest time is the median of 3 full runs on an M4 Pro, including startup:

```bash
time uv run sre-ingest --chunker header_recursive --collection knowledge_base
time uv run sre-ingest --chunker semantic --collection knowledge_base_semantic
```

| Slice | hit@5 (dense / hybrid) | recall@5 | precision@5 | MRR |
|---|---|---|---|---|
| `single_doc` | 0.920 / 1.000 | 0.920 / 1.000 | 0.527 / 0.470 | 0.840 / 0.877 |
| `multi_doc` | 1.000 / 1.000 | 0.800 / 0.700 | 1.000 / 1.000 | 1.000 / 1.000 |
| `rewrite` | 0.900 / 0.900 | 0.800 / 0.850 | 0.508 / 0.458 | 0.800 / 0.783 |
| **All answerable** | **0.925 / 0.975** | **0.875 / 0.925** | **0.581 / 0.533** | **0.850 / 0.869** |

**Findings:**
1. **No clear winner between chunkers.** In dense mode, both miss the same 3 questions. In hybrid mode, semantic finds one more question (`q024`) but ranks slightly worse (MRR 0.869 vs 0.879).
2. **The search mode matters more than the chunker.** Switching to hybrid fixed misses with both chunkers. Switching chunkers fixed none in dense mode and one in hybrid.
3. **It doesn't fix multi-doc recall.** Recall on `multi_doc` goes from 0.70 to 0.80 in dense mode, but from 0.80 to 0.70 in hybrid. With 5 questions, each step is a single document.
4. **Semantic chunks have no size limit.** The longest is 2,014 characters, because the chunker only splits at sentence ends and some command blocks and lists have none.
5. **Semantic ingest is 3.7 times slower.** It embeds about 2,000 sentence groups just to find the split points, before embedding the final chunks. This only affects ingest, not search.

**Decision:** the agent uses **header + recursive with hybrid search**. Results are about equal, and this chunker is simpler, ingests 3.7 times faster, and doesn't rely on the unmaintained `langchain-experimental` package.

**Next:** the agent, to see whether its own queries find what the user's wording can't.

## Lab 5: First agent run

**Setup:** `qwen3.5:9b` via Ollama, the `search_runbooks` tool on the Lab 2 configuration, and at most 3 searches. This is a first look at **10 hand-picked questions** (7 answerable, 3 out of scope), including both Lab 2 misses. It is too small for averages.

| Check | Result |
|---|---|
| Correct decision (answer or refuse) | 10 of 10 |
| Out-of-scope questions refused, with no citations | 3 of 3 |
| Answers citing a doc the agent never retrieved | 0 |

**Findings:**
1. **The agent's own queries fix both Lab 2 misses.** It found `RB-26` on the first search for `q024` and `q040`, by adding words like "severity" and "incident escalation" that the user didn't use.
2. **It searches again before refusing.** It used 2 searches for the Terraform question and 3 for the Jenkins question.
3. **An answer can be correct but incomplete.** For the two-part question `q028`, it found both docs but answered only from the postmortem, leaving out that suppressed SMS are never sent later. Retrieval metrics can't see this, which is why the LLM judge is needed.
4. **Ollama can't force structured output through tools.** Its OpenAI-compatible API ignores `tool_choice`, so the model sometimes replied in plain text. A rule in the system prompt fixed this, and a second formatting call is the fallback.

**Next:** run the agent on all 50 questions, and compare 1 vs 3 searches (Lab 6).

## Lab 6: Agent on all 50 questions, 1 vs 3 searches

**Setup:** the agent from Lab 5 on the full golden set, run twice. The only change is the search limit (`run_limit`): 1 or 3. Retrieval metrics count every document from all of the agent's searches. Every wrong decision was a wrong refusal.

| Metric | Lab 2 (no agent) | Limit 1 | Limit 3 |
|---|---|---|---|
| Hit | 0.950 | 0.950 | **1.000** |
| Recall | 0.912 | 0.912 | **0.975** |
| Decision accuracy | - | 0.880 | **0.940** |
| Refuse precision / recall / F1 | - | 0.625 / 1.000 / 0.769 | **0.769 / 1.000 / 0.870** |
| Wrong refusals (of 40) | - | 6 | **3** |
| Citation precision / recall | - | 0.794 / 0.912 | 0.757 / 0.932 |
| Searches per question | 1 | 1.00 | 1.36 |

Citation metrics cover only the answered questions (34 and 37), so don't compare them directly between the two limits.

| Slice | Recall (limit 1 / 3) | Correct decisions (limit 1 / 3) | Searches (limit 3) |
|---|---|---|---|
| `single_doc` | 0.92 / 1.00 | 0.84 / 0.92 | 1.2 |
| `multi_doc` | 0.90 / 1.00 | 0.80 / 1.00 | 1.4 |
| `rewrite` | 0.90 / 0.90 | 0.90 / 0.90 | 1.1 |
| `out_of_scope` | - | 1.00 / 1.00 | 2.0 |

**Findings:**
1. **One rewritten query is no better than the user's own words.** With limit 1, the agent finds `RB-26` for both Lab 2 misses (`q024`, `q040`), but loses the right doc on two other questions (`q008`, `q018`). Recall stays at 0.912.
2. **Searching again is what helps.** With limit 3, it finds at least one right doc for every question, and wrong refusals drop from 6 to 3, for 0.36 more searches per question.
3. **It never answered an out-of-scope question.** When it is wrong, it is too careful, which is the safer mistake during an incident.
4. **The right document isn't always the right section.** In all 3 remaining wrong refusals (`q014`, `q020`, `q033`), search returned the right runbook but not the section with the answer. The agent then gave up after one search. Doc-level metrics count these as found.
5. **A correct decision can still be a wrong answer.** `q036` asks how to roll back the order service, and the agent gave the commands for `checkout-api`. Decision accuracy can't see this, which is why the LLM judge is next.
6. **It often cites one document too many.** 17 of 37 answers cite a doc outside the expected list, often a related postmortem. No citation was invented.
7. **The formatting fallback needed a fix.** When the last message is the model's own, Ollama continues it instead of replying, so the fallback returned nothing. Ending with a user message fixed it.

**Reproduced in `src/`:** `uv run sre-eval --agent` gives the same numbers, with the same search queries and decisions on all 50 questions. It takes about an hour on an M4 Pro. That makes the result repeatable, but the gap is still only 3 questions, so it shows a direction, not proof.

**Next:** an LLM judge to score whether the answers are right, not only whether the agent answered.

## Lab 7: LLM as a judge

**Setup:** `gemma4:12b`, a different model family from the agent, scores the 37 questions the agent answered in the Lab 6 run with 3 searches. It gives each answer a **correctness** score from 1 to 5 against the reference answer. As a side check, it lists every claim in the answer with its evidence and flags answers with unsupported claims (**faithfulness**).

**Can the judge be trusted?** I compared it with 10 labelled answers first. The labels were drafted by an AI and reviewed by me.

| Judge vs labels (10 answers) | Agreement |
|---|---|
| Correctness, within 1 point | **9 of 10** |
| Correctness, same score | 7 of 10 |
| Faithfulness, same score | 7 of 10 |

**Results on all 37 answers:**

| Slice | Answers | Correctness (1-5) | Scoring 4 or 5 |
|---|---|---|---|
| `single_doc` | 23 | 4.61 | 96% |
| `multi_doc` | 5 | 3.80 | 60% |
| `rewrite` | 9 | 3.78 | 56% |
| **All** | **37** | **4.30** | **81%** |

**Findings:**
1. **Simple questions get good answers. Vague and two-part questions are the weak spot.** This is much clearer here than in the decision accuracy, which was 0.90 for `rewrite` and 1.00 for `multi_doc`.
2. **The judge is too generous, so read 4.30 as an upper limit.** It never scored below a label. A manual check of the other 26 high scores found 3 that should be lower (`q003`, `q027`, `q034`).
3. **The agent sometimes presents a past incident as the present.** For `q034`, a customer payment that shows as pending, it says "No customer was charged twice". That was true in the postmortem, but nobody has checked it for the current problem. The claim has evidence, so the faithfulness check accepts it.
4. **Faithfulness is only a hint.** It flagged 5 answers, and only `q013` had a real problem. It also missed the made-up step in `q008`.
5. **A chunk cut in the wrong place can lead to a made-up step.** In `q008`, the chunk ends in the middle of the health check command, and the agent described a check that isn't in the runbook.
6. **I dropped a relevance score.** The judge gave almost every answer the same score, whichever way it was asked.
7. **Thinking had to be turned off.** With thinking on, the judge often used up all its tokens and returned nothing.

The full run gave the 10 Lab 7 answers exactly the same scores again.
