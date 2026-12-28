from typing import Any

from langchain.agents import create_agent
from langchain.agents.middleware import ToolCallLimitMiddleware
from langchain.agents.structured_output import ToolStrategy
from langchain_core.callbacks import BaseCallbackHandler
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.runnables import RunnableConfig
from langgraph.graph.state import CompiledStateGraph

from sre_assistant.helpers.document import dedupe_doc_ids
from sre_assistant.llm import get_chat_model
from sre_assistant.retrieval.tools import search_runbooks

from .exceptions import AgentException
from .prompts import FORMAT_PROMPT, SYSTEM_PROMPT
from .schemas import RunbookAnswer

type Agent = CompiledStateGraph[Any, Any, Any, Any]


def build_agent(model: BaseChatModel | None = None, run_limit: int = 3) -> Agent:
    return create_agent(
        model=model or get_chat_model(),
        tools=[search_runbooks],
        system_prompt=SYSTEM_PROMPT.format(run_limit=run_limit),
        response_format=ToolStrategy(RunbookAnswer),
        middleware=[ToolCallLimitMiddleware(tool_name="search_runbooks", run_limit=run_limit)],
    )


async def answer_question(
    agent: Agent, query: str, callbacks: list[BaseCallbackHandler] | None = None
) -> tuple[RunbookAnswer, list[Any], list[str], int]:
    config: RunnableConfig = {"callbacks": callbacks}
    result = await agent.ainvoke({"messages": [HumanMessage(query)]}, config=config)
    answer = result["structured_response"]
    if answer is None:
        formatter = get_chat_model().with_structured_output(RunbookAnswer)
        messages = [*result["messages"], HumanMessage(FORMAT_PROMPT)]
        answer = await formatter.ainvoke(messages, config=config)

    if not isinstance(answer, RunbookAnswer):
        raise AgentException("Agent returned an invalid response")

    searches = [
        m.artifact
        for m in result["messages"]
        if isinstance(m, ToolMessage) and m.name == "search_runbooks" and m.artifact
    ]
    found = dedupe_doc_ids([doc for docs in searches for doc in docs])

    queries = [
        tc["args"]["query"]
        for m in result["messages"]
        if isinstance(m, AIMessage)
        for tc in m.tool_calls
        if tc["name"] == "search_runbooks"
    ]

    return answer, queries, found, len(searches)
