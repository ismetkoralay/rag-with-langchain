# Data card

All data here is **synthetic**. Brightcart, its services, vendors (PayNimbus, OrbitPay, TextBeam, StockPilot), incidents and numbers are invented.
No real runbooks or postmortems were copied. `world_bible.md` is the canonical fact sheet the documents were written from. **Do not ingest it.**

## Knowledge base: `knowledge_base/` (repo root)
- `runbooks/`: 30 docs (`RB-01`..`RB-30`). Alert runbooks plus procedures (rollback, kill switches, migrations, incident process, postmortem process, secret rotation).
- `postmortems/`: 15 docs (`PM-01`..`PM-15`), one per incident `INC-2026-xxx`. Summary, root cause and lessons are prose, which makes them useful for the semantic-chunking experiment.
- Some look-alike pairs are deliberate, so that retrieval has to tell them apart: RB-02 vs RB-08 (crashloops), RB-01 vs RB-16 (5xx), RB-03 vs RB-13 (latency), RB-09 vs RB-15 (queue vs courier delay).

Front matter (YAML) on every doc:
| Field | Notes |
|---|---|
| `doc_id` | `RB-xx` / `PM-xx`. Use this as the citation id and the eval label |
| `title`, `type` | `type` is `runbook` or `postmortem` |
| `services`, `team`, `alerts`, `related` | lists / strings; useful as Qdrant payload filters |
| `last_reviewed` | runbooks only |
| `incident_id`, `incident_date`, `severity`, `duration_minutes` | postmortems only |

## Golden set: `../evals/golden_set.jsonl`
One JSON object per line:
```json
{"id": "q001", "slice": "single_doc", "question": "...", "expected_doc_ids": ["RB-04"],
 "reference_answer": "...", "behaviour": "answer", "needs_rewrite": false, "smoke": true}
```
| slice | items | behaviour | notes |
|---|---|---|---|
| `single_doc` | 25 | answer | one expected doc |
| `multi_doc` | 5 | answer | runbook + postmortem |
| `rewrite` | 10 | answer | vague, slangy or typo'd; `needs_rewrite: true` |
| `out_of_scope` | 10 | refuse | `expected_doc_ids: []`; includes near-misses (a service or tool that isn't in the KB) |

`expected_doc_ids` lists every doc that answers the question (hit@k needs one of them, recall@k counts all of them).
`smoke: true` marks 10 items for the CI eval job.
The items were drafted by an LLM from the documents and then checked against them by a separate pass. Review them yourself before you rely on them.

## Test fixtures: `tests/fixtures/` (repo root)
- `kb/`: 5 docs copied from `knowledge_base/`, for fast integration tests.
- `retrieval_cases.jsonl`: `{"query", "expected_doc_id"}` pairs that must appear in the top 3 for these 5 docs.
