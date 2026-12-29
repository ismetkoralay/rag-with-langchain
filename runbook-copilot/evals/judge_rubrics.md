# LLM-as-a-judge rubrics

Run the judge only on items where the system **answered**. Refusals and citations are scored by code from the structured `RunbookAnswer` (see PLAN.md, Evals).
Judge: `gemma4:12b` through Ollama, a different model family from the agent (`qwen3.5:9b`). Temperature 0, thinking off (with it on, the model often ran out of tokens).
The prompts were developed in Lab 7 against 10 labelled answers (`judge_labels.jsonl`).

## Correctness (1-5): the main score
Inputs: `question`, `answer`, `reference_answer`. Returns a reason first, then the score.
- **5**: contains all key facts of the reference and nothing that contradicts it.
- **4**: all key facts; a minor detail may be missing or slightly imprecise.
- **3**: some key facts are missing, but nothing is wrong.
- **2**: mostly incomplete, or contains one wrong fact.
- **1**: wrong, irrelevant or contradicts the reference.

## Faithfulness (0 or 1): a side check
Inputs: `question`, `answer`, `retrieved_context` (all chunks returned by the agent's `search_runbooks` calls for this question).
The judge lists every claim in the answer, quotes the evidence from the context, and marks the claim as supported or not. Code sets the score:
- **1**: every claim is supported.
- **0**: at least one claim is not supported. The unsupported claims are saved.

It misses some errors and raises some false alarms, so use it to choose answers to check by hand, not as a quality score.

## Relevance: dropped
The judge gave almost every answer the same score, both when asked for a score directly (always 5) and when code worked it out from smaller questions (almost always 4). It couldn't tell good answers from bad ones. Correctness already catches answers that are incomplete or about the wrong service.

## Report
- Correctness: mean and the share of items scoring 4 or more, per slice (`single_doc`, `multi_doc`, `rewrite`) and overall.
- Faithfulness: the number of flagged answers and their unsupported claims.
- Agreement with the labels, next to both.
