from typing import Literal

from langchain_core.messages import HumanMessage, SystemMessage
from langchain_openai import ChatOpenAI
from pydantic import BaseModel, Field


class Claim(BaseModel):
    claim: str = Field(description="One thing the answer says, in its own words")
    evidence: str = Field(description="The exact sentence from the context that supports it, or 'none'")
    supported: bool = Field(description="True only if the evidence says the same thing as the claim")


class FaithfulnessVerdict(BaseModel):
    claims: list[Claim]


class CorrectnessVerdict(BaseModel):
    reason: str = Field(description="One or two sentences explaining the score")
    score: Literal[1, 2, 3, 4, 5] = Field(
        description="Answer score." + " Starting with poor answer at 1 to full answer at 5"
    )


async def judge_faithfulness(
    llm: ChatOpenAI, case_id: str, question: str, answer: str, context: str
) -> FaithfulnessVerdict:
    """A judge to check an agent run faithfulness agains data set."""

    FAITHFULNESS_PROMPT = """You check whether an answer is supported by the given context.

List every factual claim in the answer: each step, command, number, name and reason.
For each claim:
1. Copy the exact sentence from the context that supports it, or write "none".
2. Set supported to true only if that sentence says the same thing as the claim.

A claim is not supported if:
- the context doesn't mention it, or contradicts it
- the evidence describes a different action, purpose or result
- the evidence supports only part of the claim

Skip words repeated from the question, and lines that only name sources, such as "Citations: RB-01, RB-02".
The question is only there so you understand the answer.
Use only the context, not your own knowledge.
Don't judge whether the answer is helpful or complete."""

    judge = llm.with_structured_output(FaithfulnessVerdict)
    res = await judge.ainvoke(
        [
            SystemMessage(FAITHFULNESS_PROMPT),
            HumanMessage(
                f"<context>\n{context}\n</context>\n\n<question>\n{question}\n</question>\n\n<answer>\n{answer}\n</answer>"
            ),
        ]
    )

    if not isinstance(res, FaithfulnessVerdict):
        raise TypeError(f"Faithfulness judge did not return FaithfulnessVerdict for: {case_id}")
    if not res.claims:
        raise ValueError(f"Faithfulness judge returned no claims for: {case_id}")

    return res


async def judge_correctness(
    llm: ChatOpenAI, case_id: str, question: str, answer: str, reference: str
) -> CorrectnessVerdict:
    """A judge to check an agent run correctness agains data set."""

    CORRECTNESS_PROMPT = """You check whether an answer is correct by the given reference answer.

Score 5: contains all key facts of the reference and nothing contradicts it.
Score 4: all key facts; a minor detail may be missing or slightly imprecise.
Score 3: some key facts are missing, but nothing is wrong.
Score 2: mostly incomplete, or contains one wrong fact.
Score 1: wrong, irrelevant or contradicts the reference.

Use only the given answer and reference answer, not your own knowledge.
Don't judge whether the answer is helpful or complete, only judge by the reference answer."""

    judge = llm.with_structured_output(CorrectnessVerdict)
    res = await judge.ainvoke(
        [
            SystemMessage(CORRECTNESS_PROMPT),
            HumanMessage(
                f"<question>\n{question}\n</question>\n\n<answer>\n{answer}\n</answer>\n\n<reference-answer>\n{reference}\n</reference-answer>\n"
            ),
        ]
    )

    if not isinstance(res, CorrectnessVerdict):
        raise TypeError(f"Correctness judge did not return CorrectnessVerdict for: {case_id}")

    return res
