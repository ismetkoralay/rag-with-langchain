# LLM-as-a-judge rubrics

Run the judge only on items where the system **answered**. Refusals and citations are scored by code from the structured `RunbookAnswer` (see PLAN.md, Evals).
Run at temperature 0, with a judge from a different model family than the generator.
Each judge returns JSON: `{"score": <int>, "reason": "<one sentence>"}`.

## Faithfulness (0 or 1)
Inputs: `answer`, `retrieved_context` (all chunks returned by the agent's `search_runbooks` calls for this question).
- **1**: every factual claim in the answer (commands, numbers, names, thresholds) is supported by the retrieved context.
- **0**: at least one claim is missing from the context or contradicts it.

## Correctness (1-5)
Inputs: `question`, `answer`, `reference_answer`.
- **5**: contains all key facts of the reference and nothing that contradicts it.
- **4**: all key facts, plus minor harmless extras or slightly imprecise wording.
- **3**: some key facts are missing, but nothing is wrong.
- **2**: mostly incomplete, or contains one wrong fact.
- **1**: wrong, irrelevant or contradicts the reference.

## Relevance (1-5)
Inputs: `question`, `answer`.
- **5**: directly answers what was asked, in the on-call context, with no padding.
- **3**: partly answers, or buries the answer in unrelated material.
- **1**: does not address the question.

## Report
- Faithfulness: mean (the share of faithful answers).
- Correctness and relevance: mean and the share of items scoring 4 or more.
- Report every metric per slice (`single_doc`, `multi_doc`, `rewrite`) and overall.
