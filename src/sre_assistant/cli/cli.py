import argparse
import asyncio

from sre_assistant.agent.agent import answer_question, build_agent, stream_answer
from sre_assistant.observability.tracing import setup_tracing


def main() -> None:
    parser = argparse.ArgumentParser(description="Ask question to brightcart assistant")
    parser.add_argument("query")
    args = parser.parse_args()
    callbacks = setup_tracing()
    agent = build_agent()
    result = asyncio.run(answer_question(agent, args.query, callbacks))
    print(result)


async def run_stream_async() -> None:
    parser = argparse.ArgumentParser(description="Ask question to brightcart assistant")
    parser.add_argument("query")
    args = parser.parse_args()

    callbacks = setup_tracing()
    async for s in stream_answer(build_agent(), args.query, callbacks):
        print(s)


def stream() -> None:
    asyncio.run(run_stream_async())
